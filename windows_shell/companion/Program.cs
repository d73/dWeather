using Windows.Data.Xml.Dom;
using Windows.UI.Notifications;
using Windows.UI.StartScreen;

namespace dWeather.Tile;

static class Program
{
    internal const string TileId = "dWeather.Home";

    [STAThread]
    static int Main(string[] args)
    {
        // The companion never needs the provider credential, including on manual launches.
        Environment.SetEnvironmentVariable("VISUAL_CROSSING_API_KEY", null);
        if (args.Length == 1 && args[0] == "--task-server")
        {
            int result = 1;
            var taskThread = new Thread(() => result = BackgroundTaskServer.Run());
            taskThread.SetApartmentState(ApartmentState.MTA);
            taskThread.Start();
            taskThread.Join();
            return result;
        }
        if (args.Length == 1 && args[0] == "--primary-refresh")
            return RefreshPrimaryAsync().GetAwaiter().GetResult();
        if (args.Length == 1 && args[0] == "--refresh-now")
            return RefreshNowAsync().GetAwaiter().GetResult();
        if (args.Length == 1 && args[0] == "--task-status")
            return BackgroundTaskServer.CaptureRegistrations();
        if (args.Length == 3 && args[0] == "--probe-source" && int.TryParse(args[1], out int probePort))
        {
            try { return TileSource.FetchAsync(probePort, args[2] == "background", CancellationToken.None).GetAwaiter().GetResult() is null ? 0 : 2; }
            catch { return 1; }
        }
        if (args.Length == 1 && args[0] == "--validate")
        {
            try { TilePayload.Parse(Console.In.ReadToEnd()); return 0; }
            catch { return 1; }
        }
        if (args.Length == 1 && args[0] == "--diagnostic")
        {
            try
            {
                TileDiagnostic.CaptureAsync("diagnostic.json").GetAwaiter().GetResult();
                return 0;
            }
            catch (Exception ex)
            {
                File.WriteAllText(Path.Combine(Windows.Storage.ApplicationData.Current.LocalFolder.Path, "diagnostic.json"), System.Text.Json.JsonSerializer.Serialize(new { Error = ex.ToString() }));
                return 1;
            }
        }
        if (args.Length == 1 && args[0] == "--fixture")
        {
            try
            {

                var xml = new XmlDocument();
                xml.LoadXml("<tile><visual><binding template='TileMedium'><text>dWeather test</text><text>61° Sunny</text></binding><binding template='TileWide'><text>dWeather test</text><text>61° Sunny · sample data</text></binding></visual></tile>");
                var notification = new TileNotification(xml) { ExpirationTime = DateTimeOffset.Now.AddMinutes(10) };
                TileUpdateManager.CreateTileUpdaterForSecondaryTile(TileId).Update(notification);
                return 0;
            }
            catch (Exception ex)
            {
                File.WriteAllText(Path.Combine(Windows.Storage.ApplicationData.Current.LocalFolder.Path, "fixture-error.txt"), ex.ToString());
                return 1;
            }
        }
        if (args.Length != 0 && !(args.Length == 1 && args[0] == "home")) return 1;
        try
        {
            var values = Windows.Storage.ApplicationData.Current.LocalSettings.Values;
            int port = values.TryGetValue("tilePort", out var stored) && stored is int value && value is > 0 and <= 65535
                ? value : 8766;
            System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo($"http://127.0.0.1:{port}/")
                { UseShellExecute = true });
            return 0;
        }
        catch { return 1; }
    }

    private static async Task<int> RefreshPrimaryAsync()
    {
        try
        {
            if (!int.TryParse(Environment.GetEnvironmentVariable("DWEATHER_PORT"), out int port) || port is < 1 or > 65535)
                return 1;
            // Registration must not prevent an immediate primary-tile update if Windows denies background access.
            try { await BackgroundTaskServer.RegisterAsync(port); }
            catch { /* Registration status records the Windows error for diagnosis. */ }
            var message = await TileSource.FetchAsync(port, requireBackground: false, CancellationToken.None);
            if (message is null) return 1;
            TileUpdateManager.CreateTileUpdaterForApplication().Update(TilePayload.Parse(message));
            return 0;
        }
        catch { return 1; }
    }

    private static async Task<int> RefreshNowAsync()
    {
        try
        {
            if (!Windows.Storage.ApplicationData.Current.LocalSettings.Values.TryGetValue("tilePort", out var value) ||
                value is not int port || port is < 1 or > 65535)
                throw new InvalidOperationException("Tile port has not been configured.");
            string message = (await TileSource.FetchAsync(port, requireBackground: false, CancellationToken.None))!;
            TileUpdateManager.CreateTileUpdaterForApplication().Update(TilePayload.Parse(message));
            if (SecondaryTile.Exists(TileId))
                TileUpdateManager.CreateTileUpdaterForSecondaryTile(TileId).Update(TilePayload.Parse(message));
            BackgroundTaskServer.WriteStatus("manual-refresh-status.json", "update-sent", null);
            return 0;
        }
        catch (Exception ex)
        {
            BackgroundTaskServer.WriteStatus("manual-refresh-status.json", "failed", ex.HResult);
            return 1;
        }
    }
}







