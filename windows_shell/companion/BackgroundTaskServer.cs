using System.Runtime.InteropServices;
using System.Runtime.InteropServices.Marshalling;
using System.Text.Json;
using Windows.ApplicationModel.Background;
using Windows.Storage;
using Windows.UI.Notifications;
using Windows.UI.StartScreen;
using WinRT;

namespace dWeather.Tile;

// Windows starts this COM server for a registered background task. It exits after
// the task completes; it never creates a window or notification-area icon.
internal static partial class BackgroundTaskServer
{
    internal static readonly Guid TaskId = new("a6f5d48f-7ebc-4371-a3b8-a60dd3a5ca39");
    internal static readonly ManualResetEventSlim Completed = new(false);
    internal const string TaskName = "dWeather.LiveTile.Refresh";

    internal static int CaptureRegistrations()
    {
        try
        {
            var tasks = BackgroundTaskRegistration.AllTasks.Values.Select(task => new { task.Name, task.TaskId }).ToArray();
            string path = Path.Combine(ApplicationData.Current.LocalFolder.Path, "task-list.json");
            File.WriteAllText(path, JsonSerializer.Serialize(new { time = DateTimeOffset.UtcNow, tasks }));
            return 0;
        }
        catch (Exception ex) { WriteStatus("task-list.json", "failed", ex.HResult); return 1; }
    }

    internal static async Task RegisterAsync(int port)
    {
        string result = "failed";
        int? error = null;
        try
        {
            var access = await BackgroundExecutionManager.RequestAccessAsync();
            ApplicationData.Current.LocalSettings.Values["backgroundAccess"] = access.ToString();
            if ((int)access == 3 || access is BackgroundAccessStatus.DeniedBySystemPolicy or BackgroundAccessStatus.DeniedByUser or BackgroundAccessStatus.Unspecified)
                throw new InvalidOperationException($"Windows background access is {access}.");
            ApplicationData.Current.LocalSettings.Values["tilePort"] = port;
            foreach (var task in BackgroundTaskRegistration.AllTasks.Values)
                if (task.Name == TaskName) { result = "already-registered"; return; }
            var builder = new BackgroundTaskBuilder { Name = TaskName };
            builder.SetTaskEntryPointClsid(TaskId);
            builder.SetTrigger(new TimeTrigger(15, false));
            builder.Register();
            result = "registered";
        }
        catch (Exception ex) { error = ex.HResult; throw; }
        finally { WriteStatus("registration-status.json", result, error); }
    }

    internal static void WriteStatus(string filename, string result, int? error)
    {
        try
        {
            string path = Path.Combine(ApplicationData.Current.LocalFolder.Path, filename);
            File.WriteAllText(path, JsonSerializer.Serialize(new { result, error, time = DateTimeOffset.UtcNow }));
        }
        catch (Exception) { /* Diagnostics must not prevent task completion. */ }
    }

    [LibraryImport("ole32.dll")]
    private static partial int CoRegisterClassObject(ref Guid classId,
        [MarshalAs(UnmanagedType.Interface)] IClassFactory factory, uint context, uint flags, out uint cookie);

    [LibraryImport("ole32.dll")]
    private static partial int CoRevokeClassObject(uint cookie);

    [LibraryImport("ole32.dll")]
    private static partial int CoInitializeEx(IntPtr reserved, uint mode);

    [LibraryImport("ole32.dll")]
    private static partial void CoUninitialize();

    [GeneratedComInterface]
    [Guid("00000001-0000-0000-C000-000000000046")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal partial interface IClassFactory
    {
        [PreserveSig] uint CreateInstance(IntPtr outer, in Guid iid, out IntPtr result);
        [PreserveSig] uint LockServer([MarshalAs(UnmanagedType.Bool)] bool locked);
    }

    [GeneratedComClass]
    internal sealed partial class Factory : IClassFactory
    {
        public uint CreateInstance(IntPtr outer, in Guid iid, out IntPtr result)
        {
            result = IntPtr.Zero;
            if (outer != IntPtr.Zero) return 0x80040110;
            if (iid != new Guid("00000000-0000-0000-C000-000000000046") && iid != typeof(IBackgroundTask).GUID)
                return 0x80004002;
            result = MarshalInterface<IBackgroundTask>.FromManaged(new TileBackgroundTask());
            return 0;
        }

        public uint LockServer(bool locked) => 0;
    }

    internal static int Run()
    {
        int initialized = CoInitializeEx(IntPtr.Zero, 0);
        if (initialized < 0) { WriteStatus("activation-status.json", "com-initialization-failed", initialized); return initialized; }
        try
        {
            var id = TaskId;
            int hr = CoRegisterClassObject(ref id, new Factory(), 4, 1, out uint cookie);
            if (hr < 0) { WriteStatus("activation-status.json", "class-registration-failed", hr); return hr; }
            WriteStatus("activation-status.json", "class-registered", null);
            try
            {
                bool completed = Completed.Wait(TimeSpan.FromMinutes(2));
                if (!completed) WriteStatus("activation-status.json", "activation-timed-out", null);
                return 0;
            }
            finally { CoRevokeClassObject(cookie); }
        }
        finally { CoUninitialize(); }
    }
}

[Guid("a6f5d48f-7ebc-4371-a3b8-a60dd3a5ca39")]
public sealed class TileBackgroundTask : IBackgroundTask
{
    public void Run(IBackgroundTaskInstance instance)
    {
        var deferral = instance.GetDeferral();
        var cancellation = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        instance.Canceled += (_, _) => cancellation.Cancel();
        _ = UpdateAsync(deferral, cancellation);
    }

    private static async Task UpdateAsync(BackgroundTaskDeferral deferral, CancellationTokenSource cancellation)
    {
        string result = "not-configured";
        int? error = null;
        try
        {
            var settings = ApplicationData.Current.LocalSettings.Values;
            if (!settings.TryGetValue("tilePort", out var storedPort) || storedPort is not int port || port is < 1 or > 65535)
                return;
            var message = await TileSource.FetchAsync(port, requireBackground: true, cancellation.Token);
            if (message is null)
            {
                result = "disabled-or-unavailable";
                return;
            }
            TileUpdateManager.CreateTileUpdaterForApplication().Update(TilePayload.Parse(message));
            if (SecondaryTile.Exists(Program.TileId))
                TileUpdateManager.CreateTileUpdaterForSecondaryTile(Program.TileId).Update(TilePayload.Parse(message));
            result = "update-sent";
        }
        catch (Exception ex) { result = "failed"; error = ex.HResult; }
        finally
        {
            BackgroundTaskServer.WriteStatus("background-status.json", result, error);
            cancellation.Dispose();
            deferral.Complete();
            BackgroundTaskServer.Completed.Set();
        }
    }
}
