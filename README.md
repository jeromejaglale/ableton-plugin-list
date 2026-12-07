# List VST/AU in Ableton projects

## Some use cases
- rediscover plugins used in old projects.
- make a quick inventory of the plugins used in a project to send them to a collaborator.
- find out the plugins you need when moving to a new computer.
- check Apple Silicon compatibility of the plugins you actually used before upgrading macOS.

## Features
- Scan a single project or an entire folder of projects.
- Supports VST2, VST3 and Audio Units (AU).
- Displays Ableton version for each project.
- Detects plugin version when available.
- Identifies Apple Silicon and Intel plugin architectures.
- Lists plugins even if they are no longer installed.
- Read only, does not modify your projects at all.

## Requirements
- macOS (Intel or Apple Silicon)
- Python 3.10 or later (installation explained below)

No additional Python packages required.

## Examples

### Scan a single project file (.als)

```bash
python3 ableton_plugin_list.py only_with_the_night.als
```

Output:
```
Project: only_with_the_night.als | Ableton Live 12.4.16 | 1 plugin
  [VST2] Crystalline v1.8 [ARM/Intel]
```

### Scan a folder containing Ableton project folders

If an Ableton project folder contains multiple .als files, only the most recently modified .als is scanned.

```bash
python3 ableton_plugin_list.py my_ableton_projects
```

Output:
```
Project: Montreal_Vancouver_flight_2022_2.als | Ableton Live 11.0.12 [latest of 2 .als in folder] | 5 plugins
  [VST2] Pigments v6.0.4.6366 [ARM/Intel]
  [VST2] Augmented VOICES v2.0.2.6369 [ARM/Intel]
  [VST2] SEM V2 v2.13.2.5305 [ARM/Intel]
  [VST2] Augmented STRINGS v2.0.2.6369 [ARM/Intel]
  [VST2] Piano V3 v3.3.4.6366 [ARM/Intel]

Project: 539_granular_experiments.als | Ableton Live 11.0.12 | 3 plugins
  [VST2] Piano V3 v3.3.4.6366 [ARM/Intel]
  [VST2] Efx FRAGMENTS v1.3.0.5460 [ARM/Intel]
  [VST2] Rev PLATE-140 v1.7.0.5460 [ARM/Intel]

...
```

Note: Ableton's Backup folders.

## How to use it

### 1. If needed: install Python 3.10 or later

1. Download the latest Python stable realease from https://www.python.org/downloads/macos/.
2. Double-click the downloaded .pkg file and follow the instructions.

If you already have Python installed, you can check its version by running the following command in Terminal:

```bash
python3 --version
```

### 2. Download the script

1. Click the green **Code** button at the top of this GitHub page.
2. Select **Download ZIP**.
3. Unzip the downloaded file.

### 3. Run the script

No command-line experience required.

1. Open Terminal (press Command + Space, type "Terminal", and press Return).
2. Type `python3` followed by a space.
3. Drag the `ableton_plugin_list.py` file into the Terminal window.
4. Make sure there is a space after the script's path.
5. Drag an Ableton project file (.als) or a folder containing Ableton projects into the Terminal window.
6. Press Return.

The list of plugins will appear in Terminal.

### 4. Save the results to a text file (optional)

Before pressing Return in the previous step, add the following to the end of your command:

```bash
 | tee ~/Desktop/plugin_list.txt
```

The results will also be saved to a file named `plugin_list.txt` on your Desktop. If the file already exists, it will be overwritten.


## :warning: Limitations
- If the plugin version is not found in the project file, the script will try to retrieve it from the plugin installed on your Mac. So the plugin version number can be different from the one actually used in the project.
- Architecture information (Intel, ARM) comes from the plugin installed on your Mac, not from the Ableton project itself.



## License

MIT