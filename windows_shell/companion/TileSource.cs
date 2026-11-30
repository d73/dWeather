using System.Text.Json;

namespace dWeather.Tile;

internal static class TileSource
{
    internal static async Task<string?> FetchAsync(int port, bool requireBackground, CancellationToken token)
    {
        if (port is < 1 or > 65535) throw new ArgumentOutOfRangeException(nameof(port));
        using var client = new HttpClient(new HttpClientHandler { UseProxy = false, AllowAutoRedirect = false })
            { Timeout = TimeSpan.FromSeconds(4), MaxResponseContentBufferSize = 65536 };
        var service = new Uri($"http://127.0.0.1:{port}/");
        var status = await client.GetStringAsync(new Uri(service, "api/background-status"), token);
        using var json = JsonDocument.Parse(status);
        if (!json.RootElement.TryGetProperty("service", out var name) || name.GetString() != "dWeather")
            throw new InvalidOperationException("Unexpected local service.");
        if (requireBackground && (!json.RootElement.TryGetProperty("background_refresh", out var enabled) ||
            enabled.ValueKind != JsonValueKind.True)) return null;
        return await client.GetStringAsync(new Uri(service, "api/tile/rendered"), token);
    }
}
