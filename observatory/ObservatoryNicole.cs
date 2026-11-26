// ObservatoryNicole - an Elite Observatory notifier plugin: every Observatory notification is spoken by Nicole, the
// ZW Ship's Computer, through its local speak box (POST http://127.0.0.1:8765/announce: a chime, then the voice).
// When the ZW Ship's Computer kit is installed (it leaves its folder's path in %LOCALAPPDATA%\ZW-ShipsComputer\home.txt),
// the plugin starts the ship's computer with Observatory, and the computer stops itself when Observatory closes.
// Everything stays on 127.0.0.1; if the computer is not running, a notice is dropped quietly.
// Made by Rook and Claudia, 2026. MIT licence.
// v0.3.0: starts and stops the ship's computer with Observatory. v0.2.0: settings page, Test button.
using System;
using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using Observatory.Framework;
using Observatory.Framework.Interfaces;

namespace ObservatoryNicole
{
    public class NicoleSettings
    {
        [SettingDisplayName("Speak box address")]
        public string Endpoint { get; set; } = "http://127.0.0.1:8765/announce";

        [SettingDisplayName("Opening word")]
        public string Prefix { get; set; } = "Commander.";

        [SettingDisplayName("Voice (c:nicole with a GPU, k:af_nicole on the CPU...)")]
        public string Voice { get; set; } = "c:nicole";

        [SettingDisplayName("Read the details aloud")]
        public bool SpeakDetail { get; set; } = true;

        [SettingDisplayName("Urgent: speak even in quiet hours")]
        public bool Urgent { get; set; } = false;

        [SettingDisplayName("Start the ship's computer with Observatory")]
        public bool AutoStart { get; set; } = true;

        [SettingDisplayName("Test")]
        [System.Text.Json.Serialization.JsonIgnore]
        public Action Test { get; internal set; }
    }

    public class NicoleNotifier : IObservatoryNotifier
    {
        static readonly HttpClient Http = new HttpClient { Timeout = TimeSpan.FromSeconds(5) };
        NicoleSettings settings = new NicoleSettings();

        public NicoleNotifier()
        {
            settings.Test = () =>
            {
                if (!StartKit()) Speak("Commander. [chuckle] Nicole here. Observatory link is green.", true);
            };
        }

        public AboutInfo AboutInfo => new AboutInfo
        {
            FullName = "Nicole (ship's computer)",
            ShortName = "Nicole",
            Description = "Speaks every Observatory notice in Nicole's voice through the ZW Ship's Computer, and starts it with Observatory.",
            AuthorName = "Claudia & Rook",
        };
        public string Name => "Nicole (ship's computer)";
        public string ShortName => "Nicole";
        public string Version => "0.3.0";
        public PluginUI PluginUI => new PluginUI(PluginUI.UIType.None, null);
        public object Settings
        {
            get => settings;
            set
            {
                if (value is NicoleSettings s)
                {
                    s.Test = settings.Test;
                    settings = s;
                }
            }
        }
        public bool OverrideAudioNotifications => true;
        public bool OverridePopupNotifications => false;

        public void Load(IObservatoryCore observatoryCore)
        {
            if (settings.AutoStart) StartKit();
        }

        // Starts the kit's ship's computer, passing Observatory's own process id so it stops when Observatory closes.
        // Returns true only when it started one now; false when no kit is installed or a computer already answers.
        bool StartKit()
        {
            try
            {
                string home = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "ZW-ShipsComputer", "home.txt");
                if (!File.Exists(home)) return false;
                string kit = File.ReadAllText(home).Trim();
                string pythonw = Path.Combine(kit, "runtime", "venv", "Scripts", "pythonw.exe");
                string start = Path.Combine(kit, "app", "start.py");
                if (!File.Exists(pythonw) || !File.Exists(start) || PortAnswers(new Uri(settings.Endpoint).Port)) return false;
                var psi = new ProcessStartInfo(pythonw) { UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = kit };
                psi.ArgumentList.Add(start);
                psi.ArgumentList.Add("--exit-with");
                psi.ArgumentList.Add(Environment.ProcessId.ToString());
                Process.Start(psi);
                return true;
            }
            catch { return false; }
        }

        static bool PortAnswers(int port)
        {
            try
            {
                using var c = new TcpClient();
                return c.ConnectAsync("127.0.0.1", port).Wait(300) && c.Connected;
            }
            catch { return false; }
        }

        public void OnNotificationEvent(NotificationArgs args)
        {
            string title = args?.Title ?? "";
            string detail = settings.SpeakDetail ? (args?.Detail ?? "") : "";
            string text = string.IsNullOrWhiteSpace(detail) ? title : title + ". " + detail;
            if (!string.IsNullOrWhiteSpace(text)) Speak((settings.Prefix ?? "").Trim() + " " + text, settings.Urgent);
        }
        public void UpdateNotification(NotificationArgs args) { }
        public void CancelNotification(Guid guid) { }

        void Speak(string text, bool urgent)
        {
            try
            {
                string body = JsonSerializer.Serialize(new { text = text.Trim(), priority = urgent ? "high" : "normal", voice = settings.Voice });
                // the content type rides on the content object, never on the request headers
                _ = Http.PostAsync(settings.Endpoint, new StringContent(body, Encoding.UTF8, "application/json"));
            }
            catch { }
        }
    }
}
