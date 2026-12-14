# #0037 CI backend job failed editable pip install with Multiple top-level packages discovered in a flat-layout: app, alembic; ruff/mypy also had lint/type errors

- 2026-12-14T23:19:56Z `issue`: CI backend job failed editable pip install with Multiple top-level packages discovered in a flat-layout: app, alembic; ruff/mypy also had lint/type errors [backend/pyproject.toml]
- 2026-12-14T23:19:56Z `fix`: Added [tool.setuptools.packages.find] include=[app*] and ruff/mypy config in backend/pyproject.toml, fixed ruff/mypy issues in backend/app & tests [backend/pyproject.toml]
