# List plugins (VST/AU) in Ableton projects

A fast Python script that lists the plugins (VST2, VST3, AU) used in Ableton Live projects, without having to open them in Ableton.

## Use cases
- Rediscover plugins used in old projects.
- Make a quick inventory of the plugins used in a project to send them to a collaborator.
- Find out the plugins you need when moving to a new computer.
- Identify Intel-only plugins before moving to an Apple Silicon Mac.

## Features
- Scan a single project or an entire folder of projects.
- Supports VST2, VST3 and Audio Units (AU).
- Shows plugin version when available.
- Read-only: never modifies your projects.
- Displays Ableton version from each project.
- Lists plugins even if they are no longer installed.
- Identifies disabled plugins.
- Can display locally installed plugin versions, formats and architectures.


## Requirements
- macOS (Intel or Apple Silicon)
- Python 3.10 or later (installation explained below)

## Examples

### Scan a single project (.als file)

```bash
python3 ableton_plugin_list.py only_with_the_night.als
```

Output:
```
only_with_the_night.als | Ableton Live 12.4.16 | 2 plugins
  Pigments [VST3]
  Crystalline [VST2]
```

### Scan a folder of projects


```bash
python3 ableton_plugin_list.py my_ableton_projects
```

Output:
```
Montreal_Vancouver_flight_2022_2.als (latest of 2 .als in folder) | Ableton Live 11.0.12 | 5 plugins
  Pigments [VST3]
  Augmented VOICES [VST3]
  SEM V2 [VST3]
  Augmented STRINGS [VST3]
  Piano V3 [VST3]

Somwhere Else.als | Ableton Live 11.3.22 | 2 plugins
  Piano V3 [VST3]
  Augmented MALLETS [VST3]
...
```

Note: If a project contains multiple .als, the latest (most recently modified) is used.


### Include information about the locally installed plugin:
```bash
python3 ableton_plugin_list.py --show-local my_ableton_projects
```

Output:
```
Montreal_Vancouver_flight_2022_2.als (latest of 2 .als in folder) | Ableton Live 11.0.12 | 5 plugins
  Pigments [VST3]| local: [AU: v7.0.1 - ARM/Intel] [VST2: v7.0.1.6772 - ARM/Intel] [VST3: v7.0.1.6772 - ARM/Intel]
  Augmented VOICES [VST3]| local: [AU: v2.0.2 - ARM/Intel] [VST2: v2.0.2.6369 - ARM/Intel] [VST3: v2.0.2.6369 - ARM/Intel]
  SEM V2 [VST3]| local: [AU: v2.13.0 - ARM/Intel] [VST2: v2.13.0.4395 - ARM/Intel] [VST3: v2.13.0.4395 - ARM/Intel]
  Augmented STRINGS [VST3]| local: [AU: v2.0.2 - ARM/Intel] [VST2: v2.0.2.6369 - ARM/Intel] [VST3: v2.0.2.6369 - ARM/Intel]
  Piano V3 [VST3]| local: [AU: v3.3.4 - ARM/Intel] [VST2: v3.3.4.6366 - ARM/Intel] [VST3: v3.3.4.6366 - ARM/Intel]

Somwhere Else.als | Ableton Live 11.3.22 | 2 plugins
  Piano V3 [VST3]| local: [AU: v3.3.4 - ARM/Intel] [VST2: v3.3.4.6366 - ARM/Intel] [VST3: v3.3.4.6366 - ARM/Intel]
  Augmented MALLETS [VST3]| local: [AU: v2.0.2 - ARM/Intel] [VST2: v2.0.2.6369 - ARM/Intel] [VST3: v2.0.2.6369 - ARM/Intel]
```


## How to use it

### 1. If needed: install Python 3.10 or later

1. Download the latest stable realease from https://www.python.org/downloads/macos/.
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

### Save the results to a text file (optional)

Before pressing Return in the previous step, add the following to the end of your command:

```bash
 | tee ~/Desktop/plugin_list.txt
```

The results will also be saved to a file named `plugin_list.txt` on your Desktop. If the file already exists, it will be overwritten.

### Inspect locally installed plugins (optional)
To also display the versions, formats and architectures of plugins installed on your Mac, add `--show-local` to the end of your command before pressing Return. If using `tee`, it should be before: `--show-local | tee ~/Desktop/plugin_list.txt`

This can be useful when preparing to move to a new Mac, or when collaborating with other people.

ARM means Apple Silicon, Intel means Intel Macs, and ARM/Intel indicates support for both architectures.

## :warning: Limitations
- Local plugin detection is based on bundle names and may not recognize every installed plugin.
- Local plugin versions and architectures describe the currently installed plugins, not necessarily those originally used in the project.


## License

MIT