# Windows integration feasibility

## Recommended path

Keep the Python service and local web dashboard, and develop a small **packaged Windows
desktop companion** with an MSIX identity. The companion opens the dashboard, uses
Windows 10 tile notifications for the Live Tile, and implements a separate Windows 11
widget provider using Adaptive Cards. Packaging is relevant to the tile and desktop
widget provider; ordinary local notifications can also work without it. This is a design
recommendation, not a tested implementation.

- On Windows 10, an installed, pinned package can update its Start tile with a Windows
  tile notification. Microsoft documents Live Tiles as a Windows 10 feature; Windows 11
  does not support them. The tile layout is constrained by Windows templates and needs a
  real-device test. Clicking should start or locate the local service, then open the
  browser. [Microsoft: packaged desktop apps and Live Tiles](https://learn.microsoft.com/windows/msix/desktop/desktop-to-uwp-root),
  [tile overview](https://learn.microsoft.com/windows/apps/design/shell/tiles-and-notifications/).
- On Windows 11, an installed packaged desktop app can register a widget provider and
  supply an Adaptive Card. The widget must be added through the Widgets Board, has its
  own lifecycle and needs separate Windows 11 testing. [Microsoft: widget providers](https://learn.microsoft.com/en-us/windows/apps/develop/widgets/widget-providers).
- Use the same locally cached home-city data for both surfaces. The service should be
  single-instance and publish freshness metadata. An optional user-enabled startup task
  can start a background worker for updates and warning notifications after sign-in;
  closing the browser does not stop that worker. Background scheduling, reboot, disabled
  startup, sleeping/offline, duplicate alerts and API rate limits must be tested. Neither
  service nor notification delivery should be presented as guaranteed while stopped.
- Keep the API key in the existing user-managed `.env`, outside the immutable package;
  never expose it to the widget or log it. The companion needs an explicit, stable path
  to user configuration rather than assuming the MSIX install directory is writable.

## Alternative

An Edge-installed PWA can supply a Windows 11 widget using a service worker and Adaptive
Cards, with no custom desktop widget provider. It does not by itself deliver the requested
Windows 10 Live Tile. Microsoft's PWABuilder Store path requires a public endpoint rather
than localhost; local development and background refresh still require validation. A
second Windows 10-specific component would therefore remain necessary. [Microsoft: PWA
widgets](https://learn.microsoft.com/en-us/microsoft-edge/progressive-web-apps/how-to/widgets).

An unpackaged Python-only background app and startup shortcut would be simpler for
notifications, but it does not supply the required packaged Live Tile and registered
Windows 11 widget. [Microsoft: notification APIs](https://learn.microsoft.com/en-us/windows/apps/develop/notifications/).

## Prototype and acceptance checks

1. Build and locally install a minimal signed development MSIX; confirm clean uninstall.
   Determine the signing and developer-mode requirements for this device rather than
   assuming production distribution or the Microsoft Store.
2. On Windows 10, pin a tile, update it from a local fixture, click it with the browser
   closed, and verify it starts/opens the service without creating duplicates. Test
   update and stale/error states with the worker enabled and disabled.
3. On a Windows 11 device or VM, register the widget, add it from the Widgets Board,
   verify all available sizes and click behavior, and test install, removal and recovery
   after reboot. Windows 10 cannot verify the Windows 11 Widgets Board.
4. Test startup opt-in/opt-out, warning deduplication, offline/recovery and closed-browser
   behavior; make failure and data age visible. Run Visual Crossing checks only with the
   configured key and within its limits.

## Local environment observed

This machine reports Windows 10 Pro 22H2, build 19045. `dotnet` is present, but
`dotnet --list-sdks` returned no installed SDKs; `msbuild`, `makeappx` and `signtool`
were not found on PATH. This does not prove no other toolchain is installed. An actual
build will need a compatible .NET/Windows SDK and packaging/signing tools, plus access
to restore the required packages. No package has yet been built, installed, or tested.
