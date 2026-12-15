# MagiCAD MCP

[Русская инструкция](README.ru.md)

A local stdio MCP server for **MagiCAD for AutoCAD** on Windows. Inspect native objects, filter by system and location, and count components by their actual properties. An optional tool can change five properties of a distribution box in a separate working copy.

Tested on Windows with AutoCAD 2024, MagiCAD 2024 for AutoCAD and 64-bit Python 3.14. Other versions are unverified. This independent project does not include or redistribute Autodesk or MagiCAD software.

## Install

Use a Windows account that runs both AutoCAD and the MCP client. Install a 64-bit Python 3.11+ interpreter with the Windows Python launcher. Open an existing drawing in AutoCAD with MagiCAD loaded and finish any startup dialogs.

```powershell
git clone https://github.com/proovcme/magicad-mcp.git
Set-Location magicad-mcp
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
$server = (Resolve-Path .\.venv\Scripts\magicad-mcp.exe).Path
codex mcp add magicad -- $server
```

For spatial searches, set `tool_timeout_sec = 210` in the existing `[mcp_servers.magicad]` section of `~/.codex/config.toml`. Keep the registered `command` entry. The spatial worker can run for 180 seconds, so the [default Codex timeout](https://developers.openai.com/codex/mcp/) can end a call early. Check the effective setting with `codex mcp get magicad`.

Open a new Codex session. For another stdio client, use the absolute path of `magicad-mcp.exe` as its command, with no arguments. Reinstall after an update with `.\.venv\Scripts\python.exe -m pip install --upgrade .`.

The default AutoCAD ProgID is `AutoCAD.Application.24.3`. To test a different release, set `MAGICAD_ACAD_PROGID` in the server environment. The server attaches to a running instance. It cannot pick a different instance with the same ProgID. Check the returned PID and drawing before proceeding.

## Try it

> Read the current drawing's inventory. Show ten distribution boxes with system, handle, width, length and height. Group the boxes by dimensions, and report missing values separately. Do not edit the drawing.

Call `magicad_status` first. Use its exact `pid` and absolute `dwg` for every model request. The following example uses invented identifiers.

```json
{
  "pid": 1234,
  "dwg": "C:\\Example\\Level-1.dwg",
  "interfaces": ["IMCDistributionBox"],
  "system": "SA-1",
  "group_by": ["WidthB", "LengthBV", "HeightB"]
}
```

Pass that object to `magicad_schedule`. Follow `next_offset` until null. Counts refer to top-level model-space objects. Blocks, external references and paper-space contents are outside the scan. Layout details and duplicate model copies can affect totals. Verify quantities against the design before ordering.

| Tool | Purpose |
| --- | --- |
| `magicad_status` | Read PID, DWG, units, edit mode, and MagiCAD automation version. |
| `magicad_inventory` | Count typed interfaces, return sample handles, list generic graphics separately. |
| `magicad_schema` | Discover scalar properties for one handle. COM declarations do not guarantee runtime availability. |
| `magicad_find` | Filter by exact interface, system code, layer substring, or XY rectangle in WCS. |
| `magicad_compare` | Compare two exports offline by IFCGuid and flag missing fields or ambiguous identities. |
| `magicad_check_project` | Check reported EPJ and optional storey for 1–40 handles. Repeat after reopening. Empty or unavailable paths need investigation. No file access or automatic reassignment. |
| `magicad_read` | Read up to 40 handles. Specify exact fields or use the compact defaults. |
| `magicad_schedule` | Group by 1–6 properties and count matching objects with sample handles. |
| `magicad_prepare_copy` | Copy saved local DWG, EPJ, same-stem QPD and optional LIN. Verify SHA-256. |
| `magicad_edit_box` | Preview a single field change, or apply it to an isolated copy with explicit opt-in. |

### Reading data correctly

- Values retain the original COM units and formatting. Missing properties appear in `_unavailable` for explicit reads. The compact defaults omit unsupported and blank values. Schedules count missing grouping properties separately. Empty strings and dashes remain literal values.
- `PositionOfPartFCS` uses the floor coordinate system. AutoCAD WCS bounding boxes may describe just a symbol or insertion point. Use the actual size properties for dimensions.
- A distribution box may be a plenum or a pressure box. A model's product code can be a placeholder. Check the connected system, design tags and specifications.
- `MagiComSrv.MagiCAD` reports the automation version. Entity properties come from each object's typed COM interface. No C# scripting switch, arbitrary XML, PowerShell input or separate AutoCAD MCP is needed.

## Compare revisions

Run `magicad_find` with equivalent filters on each drawing. Explicitly request fields such as `["IFCGuid","WidthB","LengthBV","HeightB","PositionOfPartFCS"]`. Optionally set `bounds=true` to return `bounds_wcs` on each row. Symbol bounds may differ from physical dimensions.

Collect every page of `items` separately per drawing. Supply those arrays as `before` and `after` to `magicad_compare` (up to 2000 rows each). List the properties to compare in `fields`, excluding IFCGuid. Use compatible units and coordinate origins. Comparisons are exact and do not include the separate `bounds_wcs` values.

The result includes an unchanged pair count and paged exceptions. Compressed IFC GUIDs are case-sensitive. Invalid identifiers are reported per row and ambiguous identifiers per GUID. Empty property strings are values. Missing properties produce `incomplete`. Duplicate handles within one input are rejected. Check for regenerated GUIDs and incomplete exports before interpreting `only_before` or `only_after` as deletions or additions.

## Editing a copy

By default, drawing edits are disabled. The copy tool can create files even when edits are disabled. Use only trusted local files. The server exposes no save, close, delete, calculation, product replacement or arbitrary command tool.

1. With permission to test changes, enable the server environment variable `MAGICAD_ALLOW_COPY_EDITS=1`. For a **new** Codex registration, replace the last install command with `codex mcp add magicad --env MAGICAD_ALLOW_COPY_EDITS=1 -- $server`. Restart the client session.
2. Run `magicad_prepare_copy` using absolute paths to the saved DWG and its EPJ. Copies are stored under `%LOCALAPPDATA%\MagiCAD-MCP\copies\<id>`. Xrefs and unsaved changes are excluded. The tool does not rewrite project links.
3. Open the returned copy in AutoCAD. If necessary, close the original first. Verify the linked project with `magicad_read` using `ProjectFilePathName`. It must point at the copied EPJ. Keep the source files untouched.
4. Read the box handle, `IFCGuid` and exact old property. Pass `handle`, `guid`, `field`, `expected`, `value`, `pid` and `dwg` to `magicad_edit_box`. Preview is the default. Supported fields are `Description`, `UserVar15`, `WidthB`, `HeightB` and `LengthBV`. The last three accept positive whole millimetres up to 9999.
5. Review the preview. Only after authorization, repeat with `apply=true`. The server checks the target, previous value, GUID, project location, layer lock and read-only state, then reads the field back. It does not save. Check all connections, annotations and dependent calculations in MagiCAD before saving a copy. No automatic rollback is attempted on uncertain outcomes.

### Limits and troubleshooting

The stdio server runs locally. The MCP client can pass results including paths and model properties to its model provider. Use the client under your project’s data policy. File checks help prevent accidental edits and assume a trusted Windows user and local filesystem.

Only one MagiCAD MCP worker can use AutoCAD at a time in a Windows session. Other plugins and scripts do not share that lock. Avoid concurrent automation, switching documents or changing the drawing during a scan. An interrupted scan fails without returning partial totals.

If AutoCAD is busy, dismiss outstanding dialogs or finish the active command. The worker timeout is 180 seconds for spatial queries and 60 seconds for other calls. After a timeout, inspect AutoCAD and re-read affected properties before attempting any further edit. A model with no typed interfaces may contain proxy graphics, or MagiCAD may be unloaded.

## Development

Run `py -3 -m pip install -e .` inside a development environment (or use its Python executable directly). Run `python -m unittest discover -s tests -v`. The automated tests use synthetic data. They do not require AutoCAD. A live acceptance test should include a sandbox edit, independent save and reopen, re-reading the same GUID, and checking the original files' hashes.

Spatial queries use direct COM bounds and a 180-second worker limit. Missing system or grouping values (including blank strings) count once per object after layer and area selection. Verify a nonzero compressed IFC GUID before editing. A write is never retried, only its readback.
