# Task 01

## Overview
Build a clean, minimal Bootstrap-based web interface to recursively scan a user-specified disk or external hard drive location for eligible audio files and export the resulting file tree to a user-specified local JSON file.

## Requirements
- **UI & Styling**:
  - Develop all CSS using Bootstrap 5 as much as possible.
  - Keep the interface clean and minimal, supporting both light and dark themes on desktop and mobile viewports.
  - Perform all user interaction exclusively through the web interface.
- **Directory Scanning**:
  - Allow the user to select the source directory on a local disk or external hard drive via a web-based directory picker.
  - Recursively traverse all subdirectories under the specified location.
  - Collect all eligible audio files ending with `.mp3`, `.m4a`, `.wav`, or `.ogg` (case-insensitive).
- **JSON Export**:
  - Allow the user to select the destination directory via a web-based directory picker (with the ability to create a new folder directly in the picker) and specify the name of the generated JSON file.
  - Save the discovered file tree to that file in JSON format:
    ```json
    {
      "files": [
        {
          "filename": "",
          "filepath": ""
        }
      ]
    }
    ```
- **Completion Feedback**:
  - Upon completion of the scan and file save, display a popup (Bootstrap modal) showing the total number of eligible files read.
