# List plugins in Ableton projects

Python script listing the plugins (VST2, VST3, AU) used in Ableton Live projects.

## Requirements
- macOS
- Python 3.10 or later (installation below, if needed)

## Examples

### Listing plugins in one project

Pass the `.als` path:

```console
$ python3 ableton_plugin_list.py /Volumes/my_ssd/my_ableton_projects/Montreal_Vancouver_flight_2022.als
Montreal_Vancouver_flight_2022.als | Ableton Live 11.0.12 | 5 plugins
  Pigments [VST3]
  Augmented VOICES [VST3]
  SEM V2 [VST3]
  Augmented STRINGS [VST3]
  Piano V3 [VST3]
```

### Listing plugins for a folder of projects

Pass the folder path:

```console
$ python3 ableton_plugin_list.py /Volumes/my_ssd/my_ableton_projects
After_conference_groove.als | Ableton Live 11.0.12 | 3 plugins
  Prophet-5 V v1 [VST2]
  Spaced Out [VST3]
  TAIP [VST3] [disabled]

Montreal_Vancouver_flight_2022_2.als (latest of 2 .als in folder) | Ableton Live 11.0.12 | 5 plugins
  Pigments [VST3]
  Augmented VOICES [VST3]
  SEM V2 [VST3]
  Augmented STRINGS [VST3]
  Piano V3 [VST3]

Somewhere Else.als | Ableton Live 11.3.22 | 2 plugins
  Piano V3 [VST3]
  Augmented MALLETS [VST3]

compressors_experiments.als | Ableton Live 11.0.12 | 3 plugins
  Comp FET-76 [VST3] [disabled]
  Comp VCA-65 [VST3] [disabled]
  Comp TUBE-STA [VST3] [disabled]
...
```

Notes:
- If a project contains multiple .als files, only the most recently modified is scanned.
- The script is read-only: your projects are not changed in any way

### Also show the locally installed plugins
For each plugin found in the project file -> shows the version(s) installed on the computer, if any.

Use the `--show-local` option:

```console
$ python3 ableton_plugin_list.py --show-local /Volumes/my_ssd/my_ableton_projects/Montreal_Vancouver_flight_2022.als
Montreal_Vancouver_flight_2022.als | Ableton Live 11.0.12 | 5 plugins
  Pigments [VST3] | local: [AU: v7.0.1 - ARM/Intel] [VST2: v7.0.1.6772 - ARM/Intel] [VST3: v7.0.1.6772 - ARM/Intel]
  Augmented VOICES [VST3] | local: [AU: v2.0.2 - ARM/Intel] [VST2: v2.0.2.6369 - ARM/Intel] [VST3: v2.0.2.6369 - ARM/Intel]
  SEM V2 [VST3] | local: [AU: v2.13.0 - ARM/Intel] [VST2: v2.13.0.4395 - ARM/Intel] [VST3: v2.13.0.4395 - ARM/Intel]
  Augmented STRINGS [VST3] | local: [AU: v2.0.2 - ARM/Intel] [VST2: v2.0.2.6369 - ARM/Intel] [VST3: v2.0.2.6369 - ARM/Intel]
  Piano V3 [VST3] | local: [AU: v3.3.4 - ARM/Intel] [VST2: v3.3.4.6366 - ARM/Intel] [VST3: v3.3.4.6366 - ARM/Intel]
```

`--show-local` also works when scanning a folder of projects.


## Use cases
- Rediscover plugins used in old projects.
- Share the list of plugins used in your project with a potential collaborator.
- Someone sent you a project: quickly check which plugins are used, and see which versions you have on your computer (using `--show-local`)
- Find the plugins you actually use when moving to a new computer.
- Identify Intel-only plugins before moving to an Apple Silicon Mac.


## How to use the script

### 1. If needed: install Python 3.10 or later

If you already have Python installed, you can check its version by running the following command in Terminal:

```console
python3 --version
```

To install Python:

1. Download the latest "Stable Release" from the [Python macOS downloads](https://www.python.org/downloads/macos/).
2. Double-click the downloaded .pkg file and follow the instructions.


### 2. Download the script

1. Click the green **Code** button at the top of the [GitHub page](https://github.com/jeromejaglale/ableton-plugin-list).
2. Select **Download ZIP**.
3. Unzip the downloaded file.

### 3. Run the script

If you don't have experience with the command line:

1. Open Terminal (press Command + Space, type "Terminal", and press Return).
2. Type `python3` followed by a space.
3. Drag the `ableton_plugin_list.py` file into the Terminal window.
4. Make sure there is a space after the script's path.
5. Drag an Ableton project file (.als) or a folder containing Ableton projects into the Terminal window.
6. Press Return.

The list of plugins will appear in Terminal.

### Save the results to a text file (optional)

Before pressing Return in the previous step, add the following to the end of your command:

```console
 | tee ~/Desktop/plugin_list.txt
```

The results will also be saved to a file named `plugin_list.txt` on your Desktop. If the file already exists, it will be overwritten.

## Limitations
- Local plugin detection may not discover some installed plugins (the script uses name matching, which is not totally reliable).
