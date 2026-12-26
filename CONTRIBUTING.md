# Development

PIC2GTK is an experimental reconstruction system. There is no guarantee of
ongoing maintenance. If extending it, keep changes focused and explain their
effect on native replay, quality, physical render accounting and portability.

- Preserve the GTK 3.24 CSS model constraints and native validation boundary.
- Prefer deterministic synthetic test cases instead of bundled external assets.
- Keep job data and benchmark outputs in ignored local runtime directories.
- Refresh the manifest after reviewing source changes.
- Run the unit, browser and relevant native checks. Clearly distinguish
  simulated evidence from actual GTK validation.
- Never submit private diagnostics or system-specific data without review.

## Licensing contributions

PIC2GTK is licensed under the [MIT License](LICENSE). Contributions for
inclusion in the project should be submitted under the same license. Only
submit material you have the right to contribute, and preserve applicable
third-party notices. See [third-party dependencies](docs/THIRD_PARTY.md).
