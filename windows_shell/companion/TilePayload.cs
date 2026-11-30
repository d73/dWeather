using System.Text.Json;
using System.Xml;
using System.Xml.Linq;
using Windows.Data.Xml.Dom;
using Windows.UI.Notifications;

namespace dWeather.Tile;

// This prototype accepts only local package image URIs and a short-lived payload.
internal static class TilePayload
{
    private const int MaxLength = 65536;
    private static readonly HashSet<string> Elements = new() { "tile", "visual", "binding", "group", "subgroup", "text", "image" };
    private static readonly HashSet<string> Attributes = new() { "template", "branding", "hint-style", "hint-weight", "src",
        "hint-textStacking", "hint-align", "hint-removeMargin", "placement", "hint-overlay", "alt" };
    private static readonly HashSet<string> Images = new() { "clear-day", "clear-night", "partly-cloudy-day",
        "partly-cloudy-night", "cloudy", "rain", "snow", "sleet", "wind", "fog", "thunder-rain", "unknown" };
    private static readonly HashSet<string> Backgrounds = new() { "clear-day", "clear-night", "cloudy", "rain", "snow", "alert" };
    private static readonly Dictionary<string, HashSet<string>> Values = new()
    {
        ["template"] = new() { "TileSmall", "TileMedium", "TileWide", "TileLarge" },
        ["branding"] = new() { "name", "none" },
        ["hint-style"] = new() { "title", "subtitle", "caption", "captionSubtle" },
        ["hint-textStacking"] = new() { "center" },
        ["hint-align"] = new() { "center", "right" },
        ["hint-removeMargin"] = new() { "true" },
        ["placement"] = new() { "background" },
        ["hint-overlay"] = new() { "55" },
    };

    internal static TileNotification Parse(string message)
    {
        if (message.Length > MaxLength) throw new ArgumentException("Payload too large");
        using var json = JsonDocument.Parse(message);
        if (json.RootElement.GetProperty("type").GetString() != "update") throw new ArgumentException("Unknown command");
        var xmlText = json.RootElement.GetProperty("xml").GetString() ?? throw new ArgumentException("Missing XML");
        var expiration = json.RootElement.GetProperty("expires").GetDateTimeOffset();
        var now = DateTimeOffset.UtcNow;
        if (expiration <= now || expiration > now.AddHours(6)) throw new ArgumentException("Invalid expiry");
        var settings = new XmlReaderSettings { DtdProcessing = DtdProcessing.Prohibit, XmlResolver = null,
            MaxCharactersInDocument = MaxLength };
        using var reader = XmlReader.Create(new StringReader(xmlText), settings);
        var tree = XDocument.Load(reader);
        if (tree.Root?.Name != "tile") throw new ArgumentException("Invalid root");
        foreach (var el in tree.Descendants())
        {
            if (el.Name.NamespaceName != "" || !Elements.Contains(el.Name.LocalName)) throw new ArgumentException("Invalid element");
            foreach (var attr in el.Attributes())
            {
                if (attr.Name.NamespaceName != "" || !Attributes.Contains(attr.Name.LocalName)) throw new ArgumentException("Invalid attribute");
                if (attr.Name.LocalName == "src")
                {
                    var src = attr.Value;
                    const string weather = "ms-appx:///Assets/weather/";
                    const string compactWeather = "ms-appx:///Assets/weather-compact/";
                    const string background = "ms-appx:///Assets/backgrounds/";
                    const string ranges = "ms-appx:///Assets/ranges/";
                    bool isWeather = src.StartsWith(weather, StringComparison.Ordinal);
                    bool isCompactWeather = src.StartsWith(compactWeather, StringComparison.Ordinal);
                    bool isBackground = src.StartsWith(background, StringComparison.Ordinal);
                    bool isRange = src.StartsWith(ranges, StringComparison.Ordinal);
                    if ((!isWeather && !isCompactWeather && !isBackground && !isRange) || !src.EndsWith(".png", StringComparison.Ordinal))
                        throw new ArgumentException("Invalid image");
                    string prefix = isWeather ? weather : isCompactWeather ? compactWeather : isBackground ? background : ranges;
                    var name = src.Substring(prefix.Length, src.Length - prefix.Length - 4);
                    if (isRange)
                    {
                        var match = System.Text.RegularExpressions.Regex.Match(name, @"\Arange-([0-5])-([1-6])\z");
                        if (!match.Success || match.Groups[1].Value[0] >= match.Groups[2].Value[0])
                            throw new ArgumentException("Invalid range image");
                    }
                    else if (!((isWeather || isCompactWeather) ? Images : Backgrounds).Contains(name))
                        throw new ArgumentException("Invalid image");
                }
                else if (Values.TryGetValue(attr.Name.LocalName, out var allowed) && !allowed.Contains(attr.Value))
                    throw new ArgumentException("Invalid attribute value");
                else if (attr.Name.LocalName == "hint-weight" &&
                         (!int.TryParse(attr.Value, out int weight) || weight < 1 || weight > 100))
                    throw new ArgumentException("Invalid weight");
                else if (attr.Name.LocalName == "alt" && attr.Value.Length > 120)
                    throw new ArgumentException("Alternative text too long");
            }
        }
        var xml = new Windows.Data.Xml.Dom.XmlDocument();
        xml.LoadXml(xmlText);
        return new TileNotification(xml) { ExpirationTime = expiration };
    }
}

