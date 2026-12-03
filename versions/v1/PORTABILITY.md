# Skill pack layout

The HazardAgent workspace receives this directory as `.agents/`. Skill instructions and scripts are under `skills/`. Wrappers resolve their local Python modules from `runtime/src/disaster_db/`. Keep those sibling directories together. The pack also carries report templates, geographic data and illustration assets used by the inherited skills.

The frozen-evidence experiment supplies case material under `inputs/snapshot/`. The model process has a local shell, isolated scratch space and read-only access to the case inputs. External data retrieval is disabled. The original pack's optional scientific and rendering dependencies are listed in `runtime/requirements.txt`. Use available local capabilities when relevant to the report.

The skill names, types and relationships are recorded in `catalog.json`.
