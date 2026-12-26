# NXOpenKit Bridge Rule

When performing any NX task, always use the NXOpenKit bridge commands and their existing APIs.

- Do not create ad hoc terminal commands, Python scripts, journals, or shell code to perform an NX operation.
- Do not bypass the bridge for geometry creation, modification, selection, naming, inspection, export, or save operations.
- Use the MCP bridge tools directly and report the bridge result.
- If a required operation is not available through an existing bridge command, report that limitation instead of creating an alternate command or implementation.
