// ObservatoryNicole - an Elite Observatory notifier plugin: every Observatory notification is spoken by Nicole, the
// ZW Ship's Computer, through its local speak box (POST http://127.0.0.1:8765/announce: a chime, then the voice).
// When the ZW Ship's Computer kit is installed (it leaves its folder's path in %LOCALAPPDATA%\ZW-ShipsComputer\home.txt),
// the plugin starts the ship's computer with Observatory, and the computer stops itself when Observatory closes.
// Everything stays on 127.0.0.1; if the computer is not running, a notice is dropped quietly.
// Made by Rook and Claudia, 2026. MIT licence.
// v0.4.2: "alarm" takes true (the speak box's everyday bell) or a sound name: warm, deep, pulse, bells; a notice log
//         (%LOCALAPPDATA%\ZW-ShipsComputer\notices.jsonl, 1 MB then rolled to notices.old.jsonl) for writing callouts.
// v0.4.1: alarm bells per callout; "all" and "not" word lists, so a possible find and a confirmed one take different
//         callouts; Test a possible and Test a confirmed callout.
// v0.4.0: whisper always or in set hours (or silent then), mood and intensity, extra pause, pace, variety, callouts file,
//         Test a callout. v0.3.0: starts and stops the ship's computer with Observatory. v0.2.0: settings page, Test button.
using System;
using System.Collections.Generic;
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
        [SettingNewGroup("Speaking")]
        [SettingDisplayName("Speak box address")]
        public string Endpoint { get; set; } = "http://127.0.0.1:8765/announce";

        [SettingDisplayName("Opening word")]
        public string Prefix { get; set; } = "Commander.";

        [SettingDisplayName("Voice (c:nicole with a GPU, k:af_nicole on the CPU...)")]
        public string Voice { get; set; } = "c:nicole";

        [SettingDisplayName("Read the details aloud")]
        public bool SpeakDetail { get; set; } = true;

        [SettingDisplayName("Urgent: speak even in the speak box's quiet hours")]
        public bool Urgent { get; set; } = false;

        [SettingDisplayName("Start the ship's computer with Observatory")]
        public bool AutoStart { get; set; } = true;

        [SettingDisplayName("Test")]
        [System.Text.Json.Serialization.JsonIgnore]
        public Action Test { get; internal set; }

        [SettingNewGroup("Whisper")]
        [SettingDisplayName("Always whisper")]
        public bool WhisperAlways { get; set; } = false;

        [SettingDisplayName("Whisper during set hours")]
        public bool WhisperHours { get; set; } = false;

        [SettingDisplayName("From (HH:MM)")]
        public string WhisperFrom { get; set; } = "23:00";

        [SettingDisplayName("Until (HH:MM)")]
        public string WhisperUntil { get; set; } = "08:00";

        [SettingDisplayName("Silent instead of whispering in those hours (urgent callouts still speak)")]
        public bool SilentInHours { get; set; } = false;

        [SettingNewGroup("Style")]
        [SettingDisplayName("Mood: happy, surprised, dramatic, narration, sarcastic, angry, fear (empty: none)")]
        public string Mood { get; set; } = "";

        [SettingDisplayName("Mood intensity: 0 none, 1 once, 2 every sentence, 3 every sentence and exclaimed")]
        [SettingNumericBounds(0, 3, 1)]
        [SettingNumericUseSlider]
        public int Intensity { get; set; } = 0;

        [SettingDisplayName("Extra pause after each sentence (ms)")]
        [SettingNumericBounds(0, 2000, 50)]
        [SettingNumericUseSlider]
        public int PauseMs { get; set; } = 0;

        [SettingDisplayName("Casual pace (sentences made together, shorter pauses)")]
        public bool Casual { get; set; } = false;

        [SettingDisplayName("Variety: 50 calm to 120 lively (80 is her normal)")]
        [SettingNumericBounds(50, 120, 5)]
        [SettingNumericUseSlider]
        public int Variety { get; set; } = 80;

        [SettingNewGroup("Callouts")]
        [SettingDisplayName("Callouts file (JSON list: match, all, not, say, mood, intensity, urgent, alarm, voice, pause_ms)")]
        public string CalloutsFile { get; set; } = @"%LOCALAPPDATA%\ZW-ShipsComputer\callouts.json";

        [SettingDisplayName("Keep a notice log for writing callouts (notices.jsonl beside the callouts file)")]
        public bool NoticeLog { get; set; } = true;

        [SettingDisplayName("Test a possible find (a made-up Stratum Tectonicas notice)")]
        [System.Text.Json.Serialization.JsonIgnore]
        public Action TestCallout { get; internal set; }

        [SettingDisplayName("Test a confirmed find (a made-up Stratum Tectonicas notice)")]
        [System.Text.Json.Serialization.JsonIgnore]
        public Action TestConfirmed { get; internal set; }
    }

    public class Callout
    {
        public string Match { get; set; }
        public List<string> All { get; set; }
        public List<string> Not { get; set; }
        public JsonElement Alarm { get; set; }
        public string Say { get; set; }
        public string Mood { get; set; }
        public int? Intensity { get; set; }
        public bool? Urgent { get; set; }
        public string Voice { get; set; }
        public int? Pause_ms { get; set; }
    }

    public class NicoleNotifier : IObservatoryNotifier
    {
        static readonly HttpClient Http = new HttpClient { Timeout = TimeSpan.FromSeconds(5) };
        static readonly JsonSerializerOptions JsonIn = new JsonSerializerOptions
        { PropertyNameCaseInsensitive = true, ReadCommentHandling = JsonCommentHandling.Skip, AllowTrailingCommas = true };
        NicoleSettings settings = new NicoleSettings();
        List<Callout> callouts = new List<Callout>();
        string calloutsPath = "";
        DateTime calloutsStamp = DateTime.MinValue;

        public NicoleNotifier()
        {
            settings.Test = () =>
            {
                if (!StartKit()) Speak("Commander. [chuckle] Nicole here. Observatory link is green.", true, null);
            };
            settings.TestCallout = () => Handle("Stratum Tectonicas", "Possible biological signal on this planet", true);
            settings.TestConfirmed = () => Handle("Stratum Tectonicas", "Confirmed: scan complete", true);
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
        public string Version => "0.4.2";
        public PluginUI PluginUI => new PluginUI(PluginUI.UIType.None, null);
        public object Settings
        {
            get => settings;
            set
            {
                if (value is NicoleSettings s)
                {
                    s.Test = settings.Test;
                    s.TestCallout = settings.TestCallout;
                    s.TestConfirmed = settings.TestConfirmed;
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

        public void OnNotificationEvent(NotificationArgs args) => Handle(args?.Title ?? "", args?.Detail ?? "");
        public void UpdateNotification(NotificationArgs args) { }
        public void CancelNotification(Guid guid) { }

        void Handle(string title, string detail, bool test = false)
        {
            Callout rule = MatchCallout(title + " " + detail, out int index);
            LogNotice(title, detail, index, rule, test);
            string prefix = (settings.Prefix ?? "").Trim();
            string text;
            if (rule != null && !string.IsNullOrWhiteSpace(rule.Say))
                text = rule.Say.Replace("{prefix}", prefix).Replace("{title}", title).Replace("{detail}", detail);
            else
            {
                string d = settings.SpeakDetail ? detail : "";
                text = prefix + " " + (string.IsNullOrWhiteSpace(d) ? title : title + ". " + d);
            }
            if (!string.IsNullOrWhiteSpace(text)) Speak(text, settings.Urgent || (rule?.Urgent ?? false), rule);
        }

        // The callouts file is read again whenever it changes on disk; a broken file is skipped, never fatal.
        Callout MatchCallout(string haystack, out int index)
        {
            index = -1;
            try
            {
                string path = Environment.ExpandEnvironmentVariables(settings.CalloutsFile ?? "");
                if (string.IsNullOrWhiteSpace(path) || !File.Exists(path)) return null;
                DateTime stamp = File.GetLastWriteTimeUtc(path);
                if (path != calloutsPath || stamp != calloutsStamp)
                {
                    callouts = JsonSerializer.Deserialize<List<Callout>>(File.ReadAllText(path), JsonIn) ?? new List<Callout>();
                    calloutsPath = path;
                    calloutsStamp = stamp;
                }
                for (int i = 0; i < callouts.Count; i++)
                    if (Fits(callouts[i], haystack)) { index = i; return callouts[i]; }
            }
            catch { }
            return null;
        }

        // a rule fits when its match word is found, every "all" word is found and no "not" word is found (any case);
        // a rule with neither match nor all never fits
        static bool Fits(Callout c, string haystack)
        {
            if (c == null || (string.IsNullOrWhiteSpace(c.Match) && (c.All == null || c.All.Count == 0))) return false;
            bool has(string w) => !string.IsNullOrWhiteSpace(w) && haystack.IndexOf(w, StringComparison.OrdinalIgnoreCase) >= 0;
            if (!string.IsNullOrWhiteSpace(c.Match) && !has(c.Match)) return false;
            if (c.All != null) foreach (var w in c.All) if (!has(w)) return false;
            if (c.Not != null) foreach (var w in c.Not) if (has(w)) return false;
            return true;
        }

        static readonly object LogLock = new object();

        // one JSON line per notice heard: time, title, detail, the rule that fit (1-based) or none, and whether it was a test
        void LogNotice(string title, string detail, int index, Callout rule, bool test)
        {
            if (!settings.NoticeLog) return;
            try
            {
                string dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "ZW-ShipsComputer");
                Directory.CreateDirectory(dir);
                string p = Path.Combine(dir, "notices.jsonl");
                string line = JsonSerializer.Serialize(new Dictionary<string, object>
                {
                    ["ts"] = DateTime.Now.ToString("yyyy-MM-ddTHH:mm:sszzz"),
                    ["title"] = title,
                    ["detail"] = detail,
                    ["rule"] = index >= 0 ? index + 1 : null,
                    ["match"] = rule?.Match,
                    ["test"] = test,
                });
                lock (LogLock)
                {
                    if (File.Exists(p) && new FileInfo(p).Length > 1_000_000) File.Move(p, Path.Combine(dir, "notices.old.jsonl"), true);
                    File.AppendAllText(p, line + "\n", new UTF8Encoding(false));
                }
            }
            catch { }
        }

        // "alarm": true rings the speak box's everyday bell; a sound name (warm, deep, pulse, bells) rings that one
        static object AlarmOf(Callout rule)
        {
            if (rule == null) return false;
            if (rule.Alarm.ValueKind == JsonValueKind.True) return true;
            if (rule.Alarm.ValueKind == JsonValueKind.String) return rule.Alarm.GetString();
            return false;
        }

        static bool InWindow(DateTime now, string from, string until)
        {
            if (!TimeSpan.TryParse(from, out var a) || !TimeSpan.TryParse(until, out var b)) return false;
            var t = now.TimeOfDay;
            return a <= b ? (t >= a && t < b) : (t >= a || t < b);
        }

        void Speak(string text, bool urgent, Callout rule)
        {
            try
            {
                bool inHours = settings.WhisperHours && InWindow(DateTime.Now, settings.WhisperFrom, settings.WhisperUntil);
                if (inHours && settings.SilentInHours && !urgent) return;
                var body = new Dictionary<string, object>
                {
                    ["text"] = text.Trim(),
                    // in its own whisper hours the plugin speaks past the speak box's quiet-hours hold, softly
                    ["priority"] = (urgent || inHours) ? "high" : "normal",
                    ["voice"] = string.IsNullOrWhiteSpace(rule?.Voice) ? settings.Voice : rule.Voice,
                    ["whisper"] = settings.WhisperAlways || inHours,
                    ["mood"] = string.IsNullOrWhiteSpace(rule?.Mood) ? (settings.Mood ?? "") : rule.Mood,
                    ["intensity"] = rule?.Intensity ?? settings.Intensity,
                    ["pause_ms"] = rule?.Pause_ms ?? settings.PauseMs,
                    ["pace"] = settings.Casual ? "casual" : "steady",
                    ["temperature"] = settings.Variety / 100.0,
                    ["alarm"] = AlarmOf(rule),
                };
                // the content type rides on the content object, never on the request headers
                _ = Http.PostAsync(settings.Endpoint, new StringContent(JsonSerializer.Serialize(body), Encoding.UTF8, "application/json"));
            }
            catch { }
        }
    }
}
