"""Runtime conceptual artwork for reports, independent of scientific calculations.

The Images API creates only landscapes. All measured values, legends, labels and
causal qualifications belong to the deterministic report renderer. A persisted
manifest supports restarting this stage without downloading forecasts again.
"""
from __future__ import annotations

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import tempfile
import time
from typing import Any, Callable

HAZARDS = ("flood", "drought", "wildfire", "extreme_wind")
STYLE_VERSION = "hazard-editorial-landscape-v1"
DEFAULT_MODEL = "gpt-image-2.5-flare"
_STATUSES = {"detected", "below_threshold", "insufficient_data", "excluded_by_scope"}
_REGIONS = {"Amazon", "CenterWest", "Northeast", "Southeast", "South"}
_SCENES = {
    "flood": "A rain-fed watershed with hills, a branching river, broad floodplain, forest and a small settlement. Show repeated rain and water moving downstream as a general hydrological process.",
    "drought": "A dry-season landscape with rain-starved cropland, grassland, a retreating reservoir and vegetation under moisture stress. Use ochre soil, muted sage plants and a pale open sky.",
    "wildfire": "A hot, dry forest and grassland transition with dry vegetation, a distant small fire front and atmospheric smoke. Contrast warm ember tones with deep green surviving vegetation.",
    "extreme_wind": "A broad weather system over a rural settlement, with dramatic moving cloud layers, wind-bent trees and grass, and exposed infrastructure. Convey sustained airflow through natural motion cues.",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _json_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2).encode("utf-8")


def _digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _safe_context(context: dict) -> dict:
    """Persist only public assessment metadata, never arbitrary input or secrets."""
    result: dict[str, Any] = {"assessments": []}
    for key in ("forecast_start", "forecast_end"):
        value = str(context.get(key, ""))
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            result[key] = value
    rows = context.get("assessments", context.get("assessment_results", context.get("signals", [])))
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            hazard = row.get("hazard", row.get("hazard_type", ""))
            if not isinstance(hazard, str):
                continue
            if hazard in ("gale", "storm"):
                hazard = "extreme_wind"
            if hazard not in HAZARDS:
                continue
            region = row.get("region")
            status = row.get("status", "detected")
            result["assessments"].append({
                "hazard": hazard,
                "region": region if isinstance(region, str) and region in _REGIONS else "Brazil",
                "status": status if isinstance(status, str) and status in _STATUSES else "insufficient_data",
            })
    result["assessments"] = sorted(result["assessments"], key=lambda row: (row["hazard"], row["region"], row["status"]))
    return result


def _prompt(hazard: str, context: dict) -> str:
    detected = sorted({row["region"] for row in context["assessments"] if row["hazard"] == hazard and row["status"] == "detected"})
    region_note = ", ".join(detected) if detected else "Brazilian landscapes"
    return (
        "Create a sophisticated scientific editorial landscape illustration for a disaster risk assessment report. "
        "Wide cinematic composition, refined painterly realism, physically coherent terrain, atmospheric depth, "
        "clean natural lighting, nuanced textures, navy and teal editorial palette with restrained hazard-specific accents. "
        "Compose the important landscape across the middle half of the image, with generous uncluttered sky above. "
        f"The landscape may evoke {region_note}; it must not depict an identifiable real event or an exact geographic map. "
        + _SCENES[hazard]
        + " This is a general conceptual explanation, not a prediction, observation, satellite image or evidence of impacts. "
        "Do not imply that soil saturation, streamflow, fire ignition, casualties or property damage have been measured. "
        "No people in danger, no numerical values, no dates, no labels, no letters, no legends, no arrows, no logos, no borders. "
        "The report adds precise vector labels separately. Produce artwork only."
    )


def _png(data: bytes) -> bytes:
    if len(data) > 32 * 1024 * 1024 or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("invalid_image_payload")
    from PIL import Image
    with Image.open(io.BytesIO(data)) as image:
        if image.format != "PNG" or image.width * image.height > 16_000_000:
            raise ValueError("invalid_image_payload")
        image.verify()
    return data


@contextmanager
def _cache_lock(path: Path):
    # The deployed Linux agent and local macOS both support flock. Holding the
    # content-key lock through generation prevents duplicate concurrent charges.
    import fcntl
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def _failure(exc: Exception) -> tuple[str, bool]:
    """Classify without serializing provider messages, headers or request secrets."""
    status = getattr(exc, "status_code", None)
    body = getattr(exc, "body", None)
    error = body.get("error", body) if isinstance(body, dict) else {}
    code = error.get("code") if isinstance(error, dict) else None
    if isinstance(code, str) and code in {"insufficient_quota", "billing_hard_limit_reached", "billing_not_active"}:
        return "quota_or_billing", False
    if status in (401, 403):
        return "authentication_or_access", False
    if status == 429:
        return "rate_limited", True
    if status in (408, 409) or isinstance(status, int) and status >= 500:
        return "provider_temporarily_unavailable", True
    if type(exc).__name__ in {"APITimeoutError", "APIConnectionError", "TimeoutException", "ConnectError"} or isinstance(exc, (TimeoutError, ConnectionError)):
        return "connection_or_timeout", True
    if isinstance(exc, (ValueError, IndexError, AttributeError)):
        return "invalid_image_response", False
    return "image_generation_failed", False


def _default_client():
    key = os.environ.get("REPORT_IMAGE_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not key:
        return None
    from openai import OpenAI
    # Retry once at this layer only; SDK-level retries would multiply requests.
    return OpenAI(api_key=key, timeout=180.0, max_retries=0)


def generate_report_visuals(
    context: dict,
    output_dir: str | Path,
    *,
    cache_dir: str | Path | None = None,
    model: str | None = None,
    quality: str | None = None,
    size: str = "1536x1024",
    client: Any = None,
    max_workers: int = 2,
    max_attempts: int = 3,
    progress: Callable[[dict], None] | None = None,
    enabled: bool = True,
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    """Generate/cache all four scenes and persist progress, including failures.

    ``client`` permits dependency injection for tests. ``enabled=False`` is an
    explicit offline mode: valid cached images remain usable, new calls are not
    attempted. Image failures never change assessment results or invent artwork.
    """
    output = Path(output_dir).expanduser().resolve()
    cache = Path(cache_dir or os.environ.get("REPORT_IMAGE_CACHE_DIR") or output / "cache").expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    selected_model = model or os.environ.get("REPORT_IMAGE_MODEL") or DEFAULT_MODEL
    selected_quality = quality or os.environ.get("REPORT_IMAGE_QUALITY") or "high"
    safe_context = _safe_context(context)
    input_hash = _digest(_json_bytes(safe_context))
    manifest_path = output / "visuals.manifest.json"
    manifest = {
        "schema_version": 1, "style_version": STYLE_VERSION,
        "started_at": _now(), "status": "running", "model": selected_model,
        "quality": selected_quality, "size": size, "context": safe_context,
        "input_sha256": input_hash, "cache_dir": str(cache),
        "manifest_path": str(manifest_path), "assets": {},
    }
    client_error = None
    if client is None and enabled:
        try:
            client = _default_client()
        except Exception:
            client_error = "client_initialization_failed"

    def persist() -> None:
        _atomic_write(manifest_path, _json_bytes(manifest))

    def emit(event: dict) -> None:
        if progress:
            try:
                progress(event)
            except Exception:
                pass  # An optional UI callback must not discard generated assets.

    for index, hazard in enumerate(HAZARDS, start=2):
        prompt = _prompt(hazard, safe_context)
        request = {"model": selected_model, "quality": selected_quality, "size": size,
                   "prompt": prompt, "style_version": STYLE_VERSION, "input_sha256": input_hash}
        manifest["assets"][hazard] = {
            "hazard": hazard, "page": index, "status": "pending", "prompt": prompt,
            "model": selected_model, "style_version": STYLE_VERSION,
            "input_sha256": input_hash, "cache_key": _digest(_json_bytes(request)),
            "path": None, "sha256": None, "attempts": 0,
            "interpretation": "general_conceptual_illustration",
        }
    persist()
    emit({"stage": "generate_report_visuals", "status": "running", "completed": 0, "total": 4})

    def produce(hazard: str) -> dict:
        asset = dict(manifest["assets"][hazard])
        cache_key = asset["cache_key"]
        png_path, metadata_path = cache / f"{cache_key}.png", cache / f"{cache_key}.json"
        destination = output / f"{hazard}.png"
        try:
            with _cache_lock(cache / f"{cache_key}.lock"):
                try:
                    metadata = json.loads(metadata_path.read_text())
                    data = _png(png_path.read_bytes())
                    if metadata.get("cache_key") == cache_key and metadata.get("sha256") == _digest(data):
                        _atomic_write(destination, data)
                        asset.update(status="cached", path=str(destination), sha256=_digest(data),
                                     generated_at=metadata.get("generated_at"), request_id=metadata.get("request_id"))
                        return asset
                except (OSError, ValueError, KeyError, AttributeError, TypeError, SyntaxError):
                    pass
                if not enabled or client is None:
                    asset.update(status="failed", error_code="generation_disabled" if not enabled else client_error or "missing_api_key")
                    return asset
                for attempt in range(1, max(1, min(3, max_attempts)) + 1):
                    asset["attempts"] = attempt
                    try:
                        response = client.images.generate(model=selected_model, prompt=asset["prompt"],
                                                          size=size, quality=selected_quality,
                                                          output_format="png", n=1)
                        data = _png(base64.b64decode(response.data[0].b64_json, validate=True))
                        asset.update(status="generated", path=str(destination), sha256=_digest(data),
                                     generated_at=_now(), request_id=getattr(response, "_request_id", None))
                        _atomic_write(png_path, data)
                        _atomic_write(metadata_path, _json_bytes(asset))
                        _atomic_write(destination, data)
                        return asset
                    except Exception as exc:
                        code, retryable = _failure(exc)
                        if retryable and attempt < max(1, min(3, max_attempts)):
                            sleep(min(8.0, 2.0 ** attempt))
                            continue
                        asset.update(status="failed", error_code=code, path=None, sha256=None)
                        return asset
        except OSError:
            asset.update(status="failed", error_code="asset_storage_failed", path=None, sha256=None)
        return asset

    with ThreadPoolExecutor(max_workers=max(1, min(2, max_workers))) as executor:
        jobs = {executor.submit(produce, hazard): hazard for hazard in HAZARDS}
        for completed, job in enumerate(as_completed(jobs), start=1):
            hazard = jobs[job]
            try:
                manifest["assets"][hazard] = job.result()
            except Exception:
                manifest["assets"][hazard].update(status="failed", error_code="visual_stage_failed")
            persist()
            emit({"stage": "generate_report_visuals", "hazard": hazard,
                  "status": manifest["assets"][hazard]["status"], "completed": completed, "total": 4})
    manifest["completed_at"] = _now()
    manifest["ready_count"] = sum(asset["status"] in ("generated", "cached") for asset in manifest["assets"].values())
    manifest["status"] = "complete" if manifest["ready_count"] == 4 else "partial"
    persist()
    emit({"stage": "generate_report_visuals", "status": manifest["status"],
          "completed": 4, "total": 4, "ready_count": manifest["ready_count"]})
    return manifest


def retry_report_visuals(manifest_path: str | Path, **options: Any) -> dict:
    """Retry the saved visual stage; successful cached assets incur no new call."""
    path = Path(manifest_path).expanduser().resolve()
    saved = json.loads(path.read_text(encoding="utf-8"))
    if saved.get("schema_version") != 1 or not isinstance(saved.get("context"), dict):
        raise ValueError("Unsupported report visual manifest")
    config = {"cache_dir": saved.get("cache_dir"), "model": saved.get("model"),
              "quality": saved.get("quality"), "size": saved.get("size", "1536x1024")}
    config.update(options)
    return generate_report_visuals(saved["context"], path.parent, **config)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--context", type=Path, help="Assessment JSON containing assessments or signals")
    source.add_argument("--retry-manifest", type=Path)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--cache-dir", type=Path)
    parser.add_argument("--model")
    args = parser.parse_args()
    options = {key: value for key, value in {"cache_dir": args.cache_dir, "model": args.model}.items() if value is not None}
    if args.retry_manifest:
        result = retry_report_visuals(args.retry_manifest, **options)
    else:
        if args.output_dir is None:
            parser.error("--output-dir is required with --context")
        result = generate_report_visuals(json.loads(args.context.read_text()), args.output_dir, **options)
    print(json.dumps({"status": result["status"], "ready_count": result["ready_count"],
                      "manifest_path": result["manifest_path"]}))


if __name__ == "__main__":
    main()
