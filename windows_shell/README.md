# Windows Start tile

The `dWeather.Tile` MSIX companion supplies Windows 10 Start tile identity and receives cache-only weather updates from the local dWeather service. Pin the app from the Windows Start app list. The web dashboard does not provide a tile preview or a pin command.

The primary-tile update and its size assets are being tested on Windows. A separate one-time scheduled test sent an update successfully; the recurring Windows background task has not yet been verified. A successful build or registration does not establish native rendering or recurring delivery.

Build with .NET 8 and the Windows SDK using `build-prototype.ps1` with a version higher than the installed package. MSIX signing requires a certificate whose subject matches the manifest publisher, `CN=dWeather`. Do not distribute the signing private key. See `REPLACEMENT_CLEANUP.md` for removal of this machine's package and public trust entry.

The service launches the fixed primary-update alias with a restricted environment and does not pass the Visual Crossing key. The WindowsApps alias is user-controlled and is not a security boundary against other processes running as the same user.
