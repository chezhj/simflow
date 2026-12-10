# Upgrading the xFlow plugin from 1.x to 2.0.1

**You need:** X-Plane 12 and [XPPython3](https://xppython3.readthedocs.io/) 4.8.0 or newer.

**Plugin:** [xFlow plugin 2.0.1](https://github.com/chezhj/simflow/releases/tag/plugin-v2.0.1). Download `xflow-plugin.zip`. All plugin releases are [here](https://github.com/chezhj/simflow/releases?q=plugin&expanded=true).

**Updater:** [SkunkCrafts Updater](https://updater.skunkcrafts.com) (free), for later updates.

## Steps

The updater cannot migrate a 1.x install, so do this by hand with X-Plane closed:

1. Extract `xflow-plugin.zip` so the whole `PI_xFlow/` folder sits in `X-Plane 12/Resources/plugins/PythonPlugins/`.
2. Copy `PythonPlugins/xFlow/config.ini` to `PythonPlugins/PI_xFlow/config.ini`. Or start X-Plane once and paste your API key again.
3. Delete the old `PythonPlugins/PI_xFlow.py` file and the old `PythonPlugins/xFlow/` folder.
4. Start X-Plane. The connection dot in SimFlow should turn green.

From now on, close X-Plane, open the SkunkCrafts Updater, select your X-Plane folder and update xFlow when it is offered. Your `config.ini` is never overwritten.

## Troubleshooting

If the dot stays grey, check `XPPython3Log.txt` (next to `Log.txt` in the X-Plane folder) for lines starting `[xFlow]`.
