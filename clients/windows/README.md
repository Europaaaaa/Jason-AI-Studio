# Windows desktop client source

This launcher opens a dedicated Edge app window using a loopback-only private Studio connection. It does not change system proxy settings or existing FLClash profiles. The deployed personal version was tested from Windows with a real HTTPS 200 response and valid TLS; the generic source here contains no personal endpoint or private configuration.

Build with the Windows .NET Framework C# compiler, or adapt for current .NET Desktop SDK. Place your separately obtained, verified compatible connection executable as `StudioConnection.exe`, and your own private Studio-only connection profile as `private/studio.yaml`. It must bind only 127.0.0.1 on port 18948, disable TUN and LAN, route only the private Studio origin/address, and reject every other route. The operator is responsible for validating the profile and core. Create `studio-origin.txt` with your own private HTTPS origin (no credentials in the URL). Never commit these files, browser state, generated build files or log files. The launcher does not bundle any third-party executable or real private access materials.

Launching the app automatically checks the private connection and opens Studio. Close the launcher or click Disconnect when finished. Keep the launcher running while using the app window. Ordinary browser sessions and the original proxy settings stay independent.
