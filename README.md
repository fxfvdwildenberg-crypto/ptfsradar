# ATC365 PTFS Flight Tracker — PC Beta

A local Windows desktop prototype that reads selected regions of the PTFS screen.

## What this beta does

- Captures the primary Windows display locally.
- Lets you select screen regions for Speed, Altitude, Heading, Flaps, Landing Gear, Advanced Mode, visible warnings and the minimap.
- Uses Tesseract OCR to read selected text areas.
- Shows the minimap crop as a preview.
- Writes the latest recognized values to \`latest_telemetry.json\`.
- Saves selected screen regions in \`tracker_config.json\`.

## Important limitations

This is an early PC prototype, not a finished/live ATC365 tracker.

- OCR accuracy depends on PTFS resolution, UI scale, contrast and the selected crop.
- The app does not yet detect the aircraft icon or calculate coordinates from the minimap.
- A blank warning area is reported as \`UNKNOWN\`, not “no failures”.
- Missing or unreadable indicators remain \`UNKNOWN\`; values are never guessed.
- There is no network connection, Supabase integration or website upload in this beta.
- Initial setup requires manual screen-area calibration.

## Requirements

- Windows 10/11
- Python 3.10 or newer
- Tesseract OCR for Windows

The app checks the common Tesseract installation path:
\`C:\Program Files\Tesseract-OCR\tesseract.exe\`.
If yours is elsewhere, set the \`TESSERACT_CMD\` environment variable to the full executable path.

## Run

1. Install Tesseract OCR.
2. Open this repository folder in File Explorer.
3. Double-click \`run.bat\`.
4. In PTFS, open the cockpit / Flight Kit.
5. In the tracker, click **Calibrate screen** and select the visible value areas.
6. Click **Start capture**.

Keep the PTFS screen visible while capturing. Use small crops around individual values. For Heading, select the heading display or compass if your aircraft/UI has one.

## Local output

The app creates two files beside the program:

- \`tracker_config.json\` — selected screen rectangles.
- \`latest_telemetry.json\` — latest OCR values and confidence scores.

Neither file is uploaded anywhere.

## Next development stages

1. Validate OCR against real PTFS screenshots and improve aircraft/UI-specific recognition.
2. Add minimap aircraft-marker detection and map calibration.
3. Add reliable indicator classification for gear, flaps and visible warnings.
4. Add an opt-in secure connection to the ATC365 website.
5. Build an Android capture client using the same telemetry format.
