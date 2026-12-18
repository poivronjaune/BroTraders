# Configuration

- `settings-example.yaml`: the tracked template with every setting and its default value.
- `settings.yaml`: your own settings. It is not committed to Git.

Run `python -m brotools.common.settings --init` to create the local file from the
template. If the file is missing, the backend starts with the built-in defaults
and prints this command.

See [the settings guide](../docs/user/settings.md).
