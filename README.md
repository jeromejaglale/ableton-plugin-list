# List plugins in Ableton projects

Python script listing the plugins (VST2, VST3, AU) used in Ableton Live projects.

Developed with Gemini.

## Requirements
- macOS
- Python 3.10 or later (installation below, if needed)

## Use cases

* Rediscover plugins used in old projects (you'll be surprised =)).
* Identify Intel-only plugins before moving to an Apple Silicon Mac.
* Discover your most-used plugins so you can install them first when moving to a new computer.
* Make a list of your project plugins to share with a collaborator.
* Get insights into how you use your plugins.

## How to use the script

### Installation

If needed, **install Python 3.10 or later**:

* Download the latest "Stable Release" from the [Python macOS downloads](https://www.python.org/downloads/macos/) page.
* Double-click the downloaded `.pkg` file and follow the instructions.

**Download the Python script**: clone this repository, or:

* Click the green `Code` button at the top.
* Select `Download ZIP`.
* Unzip the downloaded file.

### Example 1: listing plugins in one Ableton project

```bash
$ python3 ableton_plugin_list.py jj_ableton_projects/blue_sky
```

```text
blue_sky.als | Ableton Live 11.0.12 | 6 plugins
  Pigments [VST3]
  SEM V2 [VST3]
  Augmented VOICES [VST3]
  Piano V3 [VST3] (2)
  Ozone 9 Elements [VST3]
  Youlean Loudness Meter 2 [VST3] [disabled]
```

### Example 2: listing plugins across multiple Ableton projects

```bash
$ python3 ableton_plugin_list.py jj_ableton_projects
```

```text
...

361_sunday_groove_5.als (latest of 5 .als in folder) | Ableton Live 10.1.30 | 4 plugins
  Pigments [VST3] (3)
  Kickstart v65545 [VST2] (3)
  VOX Continental V2 [VST3] (3)
  TDR Kotelnikov [VST3] (3) [disabled]

362_I miss you so much_piano.als | Ableton Live 10.1.30 | 1 plugin
  Piano V2 [VST3]

362_spaced_out.als | Ableton Live 10.1.30 | 1 plugin
  Spaced Out [VST3] (6)

363_descending_bass.als | Ableton Live 10.1.30 | 2 plugins
  Piano V2 [VST3] (2)
  Kickstart v65545 [VST2] (2)

...
```

### Example 3: also show Ableton devices

Add `--show-devices`:

```bash
$ python3 ableton_plugin_list.py --show-devices jj_ableton_projects/blue_sky
```

```text
blue_sky.als | Ableton Live 11.0.12 | 6 plugins
  Pigments [VST3]
  SEM V2 [VST3]
  Augmented VOICES [VST3]
  Piano V3 [VST3] (2)
  Ozone 9 Elements [VST3]
  Youlean Loudness Meter 2 [VST3] [disabled]
  
  Drum Rack
  EQ Eight (2)
  Chorus (2)
  Compressor (3)
  Reverb (3)
  Delay
  Glue Compressor [disabled]
```

### Example 4: show installed plugins

With `--show-local`, for each plugin found in the project file (`.als`), the script shows the corresponding plugin version(s) installed on the computer:

```bash
$ python3 ableton_plugin_list.py --show-local jj_ableton_projects/blue_sky
```

```text
blue_sky.als | Ableton Live 11.0.12 | 6 plugins
  Pigments [VST3] | local: [AU: v6.0.4 - ARM/Intel] [VST2: v6.0.4.6366 - ARM/Intel] [VST3: v6.0.4.6366 - ARM/Intel]
  SEM V2 [VST3] | local: [AU: v2.13.2 - ARM/Intel] [VST2: v2.13.2.5305 - ARM/Intel] [VST3: v2.13.2.5305 - ARM/Intel]
  Augmented VOICES [VST3] | local: [AU: v2.0.2 - ARM/Intel] [VST2: v2.0.2.6369 - ARM/Intel] [VST3: v2.0.2.6369 - ARM/Intel]
  Piano V3 [VST3] (2) | local: [AU: v3.3.4 - ARM/Intel] [VST2: v3.3.4.6366 - ARM/Intel] [VST3: v3.3.4.6366 - ARM/Intel]
  Ozone 9 Elements [VST3] | local: [VST2: v9.1.0 (9.1.0b1530) - Intel] [VST3: v9.1.0 (9.1.0b1530) - Intel]
  Youlean Loudness Meter 2 [VST3] [disabled] | local: [VST3: v2.4.3 - ARM/Intel]
```

### Example 5: saving the output to a file

Use `tee` to write the script output to a file (and still show it in the terminal).

```bash
$ python3 ableton_plugin_list.py jj_ableton_projects | tee my_plugins.txt
```

## Going further with AI

* Save the output to a file, as explained above.
* Upload that file to an AI (ChatGPT, Gemini, etc.) and ask for insights.

Example analysis by ChatGPT: https://jeromejaglale.com/shared/list_ableton_projects_plugins/analysis_chatgpt.html

### Prompt ideas

* Most-used instruments and effects?
* Most-used manufacturers?
* Which projects use the most plugins?
* Insights about my music production habits?