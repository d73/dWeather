using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using Windows.UI.StartScreen;

namespace dWeather.Tile;

// Diagnostic data stays inside this prototype package's local state.
internal static class TileDiagnostic
{
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetCurrentApplicationUserModelId(ref uint length, StringBuilder? id);

    internal static async Task CaptureAsync(string filename, bool? pinResult = null)
    {
        uint length = 0;
        int code = GetCurrentApplicationUserModelId(ref length, null);
        var id = new StringBuilder((int)length);
        if (length > 0) code = GetCurrentApplicationUserModelId(ref length, id);
        var tiles = await SecondaryTile.FindAllAsync();
        var info = new { Package = Windows.ApplicationModel.Package.Current.Id.FamilyName,
            PackageFullName = Windows.ApplicationModel.Package.Current.Id.FullName,
            User = Environment.UserName, Session = System.Diagnostics.Process.GetCurrentProcess().SessionId,
            UserSid = System.Security.Principal.WindowsIdentity.GetCurrent().User?.Value, AppId = id.ToString(), AppIdResult = code, PinResult = pinResult,
            Exists = SecondaryTile.Exists(Program.TileId), Tiles = tiles.Select(t => t.TileId).ToArray() };
        var path = Path.Combine(Windows.Storage.ApplicationData.Current.LocalFolder.Path, filename);
        await File.WriteAllTextAsync(path, JsonSerializer.Serialize(info));
    }
}

