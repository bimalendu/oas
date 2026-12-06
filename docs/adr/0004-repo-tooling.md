# 0004: Repository tooling

Status: accepted (phase 1)

- **One Python lock for all services.** `requirements/base.in` → `base.txt` holds the runtime
  dependencies; `dev.in` → `dev.txt` holds test and lint tools. Both are compiled with
  pip-tools on Python 3.13, with `--generate-hashes`, and installed with `--require-hashes`.
  Run `make lock` to re-resolve. Split per service only if their dependencies diverge.
- **oas_common** is a normal setuptools package (`libs/oas_common`). Services install it into
  their images and import it as `oas_common`.
- **Services aren't packages.** Each service runs from its own directory as the top-level
  `app` package (the layout in docs/PLAN.md). pytest and mypy run per service directory, so
  core-api's and exam-api's `app` packages never meet in one interpreter.
- **Migrations:** one Alembic script directory per module (`alembic/<module>/`), selected with
  `alembic -n <module>`. Each module keeps its version table inside its own schema. Shared env
  logic lives in `oas_common.migrations.run_env`. `python -m app.migrate` upgrades every module.
- **Frontend:** `@vitejs/plugin-react` (Vite's official React plugin) is used without React
  Compiler. `eslint-plugin-react-hooks` doesn't pull in `babel-plugin-react-compiler`.
  TypeScript stays on 6.0.x until typescript-eslint supports 7.x.
