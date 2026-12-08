# pigui

Simple utility GUI (PySide6) to move a PI stage. Depends on `pistage`.

# Installation
```powershell
uv pip install --python ~\.venvs\edyxenv --upgrade `
  --index https://spalato.github.io/edyxlib/simple/ edyx pyspan
```

# Usage

```powershell
pigui --help
pigui --port Mock
```

Settings are saved at exit to the per-user config folder (on Windows `%LOCALAPPDATA%\edyx\pigui.toml`, shared root with the other edyx packages), created on demand. The first run starts from the defaults packaged with `pigui`. Use `-c/--config-file` to use another file.
Most config parameters can be passed to the command line, and saved on successful exit. Ex: `pigui --port COM4`.

`pigui --config-path` prints the settings file path and exits, e.g. `code $(pigui --config-path)`.
