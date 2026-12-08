xFlow - X-Plane plugin for SimFlow
==================================

Requirements
------------
- X-Plane 12
- XPPython3 4.8.0 or newer (https://xppython3.readthedocs.io/)

Install
-------
1. Copy this whole folder (PI_xFlow) into:

     X-Plane 12/Resources/plugins/PythonPlugins/

   Result:
     PythonPlugins/
       PI_xFlow/
         PI_xFlow.py
         version.txt
         config.ini.example
         ...

2. Start X-Plane once. The plugin creates PI_xFlow/config.ini from
   config.ini.example and logs a line saying so.

3. Edit PI_xFlow/config.ini:
     api_key       - paste your key from the SimFlow profile page
     backend_url   - URL of the SimFlow server (simflow.vdwaal.net)
     log_level     - DEBUG / INFO / WARNING / ERROR
     poll_interval - seconds between dataref reads (default 0.5).
                     Raise it if xFlow costs you frames; the trade is a
                     longer wait before a switch change is noticed.

   Restart X-Plane (or reload the plugins) afterwards.

   Without an api_key the plugin still loads, and logs
   "api_key not set - edit config.ini" instead of making requests.

Updating
--------
Either copy the new PI_xFlow folder over the old one, or let the SkunkCrafts
Updater do it (https://updater.skunkcrafts.com): select your X-Plane folder
and update xFlow when it is offered. Close X-Plane first.

Your config.ini is never part of a release or of the updater's file list, so
an update leaves it alone. Compare it against config.ini.example now and then
to see whether new settings have appeared.

Coming from the single-file plugin (1.x)?
-----------------------------------------
Version 2.0 is a folder instead of a single file. Do this once, with X-Plane
closed:

  1. Copy PythonPlugins/xFlow/config.ini to PythonPlugins/PI_xFlow/config.ini
     (or start X-Plane once and enter your api_key again).
  2. Delete PythonPlugins/PI_xFlow.py
  3. Delete the old PythonPlugins/xFlow/ folder.

Leaving the old PI_xFlow.py in place can load it instead of the new folder,
because both have the same name. The old xFlow/ folder is harmless, but it is
where your api_key still is until you have copied it. The new plugin logs a
warning in XPPython3Log.txt if it finds either.

Source & releases
-----------------
https://github.com/chezhj/simflow/releases
