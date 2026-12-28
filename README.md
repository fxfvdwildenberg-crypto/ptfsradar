# ATC365 PTFS Flight Tracker — PC Beta

A Windows desktop beta that reads selected regions of the PTFS screen locally.

## Download and start (normal users)

1. Open the [PC Beta release page](https://github.com/fxfvdwildenberg-crypto/ptfsradar/releases/tag/pc-beta).
2. Download **ATC365-PTFS-Tracker.exe** under Assets.
3. Double-click the EXE to start the tracker.

**No Python, Tesseract OCR, or other separate software needs to be installed.** The Windows build includes the app's Python runtime, libraries, Tesseract OCR engine and English OCR data.

The first start can take a little longer while Windows starts the bundled app. Windows may show a SmartScreen warning because the beta EXE is not code-signed; only run a copy downloaded from this repository's release page.

## What this beta does

- Captures the primary Windows display locally.
- Lets you select screen regions for Speed, Altitude, Heading, Flaps, Landing Gear, Advanced Mode, visible warnings and the minimap.
- Uses bundled Tesseract OCR to read selected text areas.
- Shows the minimap crop as a preview.
- Writes the latest recognized values to `latest_telemetry.json`.
- Saves selected screen regions in `tracker_config.json`.

## Important limitations

This is an early PC prototype, not a finished/live ATC365 tracker.

- OCR accuracy depends on PTFS resolution, UI scale, contrast and the selected crop.
- The app does not yet detect the aircraft icon or calculate coordinates from the minimap.
- A blank warning area is reported as `UNKNOWN`, not “no failures”.
- Missing or unreadable indicators remain `UNKNOWN`; values are never guessed.
- There is no network connection, Supabase integration or website upload in this beta.
- Initial setup requires manual screen-area calibration.

## Local output

The EXE stores its files in:

`%LOCALAPPDATA%\ATC365\PTFS Flight Tracker\`

- `tracker_config.json` — selected screen rectangles.
- `latest_telemetry.json` — latest OCR values and confidence scores.

Neither file is uploaded anywhere.

## Development

The source version can also be run with Python for development. Install the packages in `requirements.txt` and Tesseract OCR separately, then run `run.bat`. These developer steps are not needed by users of the standalone EXE.

## Build

GitHub Actions builds a self-contained Windows EXE on pushes to `main` and publishes it to the [PC Beta release](https://github.com/fxfvdwildenberg-crypto/ptfsradar/releases/tag/pc-beta).
