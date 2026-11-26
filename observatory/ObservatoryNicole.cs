// ObservatoryNicole - an Elite Observatory plugin: every Observatory notification is spoken by Nicole, the ZW Ship's
// Computer, through its local speak box (POST http://127.0.0.1:8765/announce: a chime or an alarm, then the voice),
// with a "Nicole" tab that shows whether the ship's computer is reachable and follows every line until it is spoken.
// When the ZW Ship's Computer kit is installed (it leaves its folder's path in %LOCALAPPDATA%\ZW-ShipsComputer\home.txt),
// the plugin starts the ship's computer with Observatory, and the computer stops itself when Observatory closes.
// If the ship's computer can't be reached, the line is spoken by Windows' own voice instead (a setting, on by default).
// Everything stays on 127.0.0.1. Made by Rook and Claudia, 2026. MIT licence.
// v0.5.2: the speak box's plain verdict on the Nicole tab, and a Copy diagnostic report button.
// v0.5.1: a test button pressed again within 3 s is ignored (and shown); Windows' voice speaks one line at a time.
// v0.5.0: dropdowns and short labels in the settings; the Nicole tab (status, callouts, activity, buttons); every send
//         followed to "spoken" or to where it stopped; the contingency (start the kit, else Windows' voice); the
//         callouts file read shared, with its reason kept when it can't be read.
// v0.4.2: alarm sound names; the notice log. v0.4.1: alarm per callout, all/not. v0.4.0: whisper, style, callouts.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using Observatory.Framework;
using Observatory.Framework.Files.Journal;
using Observatory.Framework.Interfaces;

namespace ObservatoryNicole
{
    public class NicoleSettings
    {
        [SettingNewGroup("Speaking")]
        [SettingDisplayName("Voice")]
        [SettingBackingValue("VoiceChoice")]
        [JsonIgnore]
        public Dictionary<string, object> VoiceList { get => Choices.Voices(this); set { } }
        [SettingIgnore] public string VoiceChoice { get; set; } = "Nicole (acted)";

        [SettingDisplayName("Opening word")]
        public string Prefix { get; set; } = "Commander.";

        [SettingDisplayName("Read the details aloud")]
        public bool SpeakDetail { get; set; } = true;

        [SettingDisplayName("Start the ship's computer with Observatory")]
        public bool AutoStart { get; set; } = true;

        [SettingDisplayName("Test")]
        [JsonIgnore]
        public Action Test { get; internal set; }

        [SettingNewGroup("Whisper")]
        [SettingDisplayName("Whisper")]
        [SettingBackingValue("WhisperChoice")]
        [JsonIgnore]
        public Dictionary<string, object> WhisperList { get => Choices.Of(Choices.Whisper); set { } }
        [SettingIgnore] public string WhisperChoice { get; set; } = Choices.Whisper[0];

        [SettingDisplayName("From")]
        [SettingBackingValue("FromChoice")]
        [JsonIgnore]
        public Dictionary<string, object> FromList { get => Choices.Of(Choices.Times); set { } }
        [SettingIgnore] public string FromChoice { get; set; } = "23:00";

        [SettingDisplayName("Until")]
        [SettingBackingValue("UntilChoice")]
        [JsonIgnore]
        public Dictionary<string, object> UntilList { get => Choices.Of(Choices.Times); set { } }
        [SettingIgnore] public string UntilChoice { get; set; } = "08:00";

        [SettingNewGroup("Style")]
        [SettingDisplayName("Mood")]
        [SettingBackingValue("MoodChoice")]
        [JsonIgnore]
        public Dictionary<string, object> MoodList { get => Choices.Of(Choices.Moods); set { } }
        [SettingIgnore] public string MoodChoice { get; set; } = "None";

        [SettingDisplayName("Mood strength")]
        [SettingBackingValue("StrengthChoice")]
        [JsonIgnore]
        public Dictionary<string, object> StrengthList { get => Choices.Of(Choices.Strength); set { } }
        [SettingIgnore] public string StrengthChoice { get; set; } = Choices.Strength[1];

        [SettingDisplayName("Pause after sentences")]
        [SettingBackingValue("PauseChoice")]
        [JsonIgnore]
        public Dictionary<string, object> PauseList { get => Choices.Of(Choices.Pause); set { } }
        [SettingIgnore] public string PauseChoice { get; set; } = Choices.Pause[0];

        [SettingDisplayName("Variety")]
        [SettingBackingValue("VarietyChoice")]
        [JsonIgnore]
        public Dictionary<string, object> VarietyList { get => Choices.Of(Choices.Variety); set { } }
        [SettingIgnore] public string VarietyChoice { get; set; } = Choices.Variety[1];

        [SettingDisplayName("Casual pace (chatty, shorter pauses)")]
        public bool Casual { get; set; } = false;

        [SettingNewGroup("Callouts")]
        [SettingDisplayName("Alarm sound")]
        [SettingBackingValue("AlarmChoice")]
        [JsonIgnore]
        public Dictionary<string, object> AlarmList { get => Choices.Of(Choices.Alarms); set { } }
        [SettingIgnore] public string AlarmChoice { get; set; } = "warm";

        [SettingDisplayName("Keep a notice log (to write callouts from)")]
        public bool NoticeLog { get; set; } = true;

        [SettingDisplayName("If she can't be reached, use Windows' voice")]
        public bool WindowsFallback { get; set; } = true;

        [SettingNewGroup("Advanced")]
        [SettingDisplayName("Speak box address")]
        public string Endpoint { get; set; } = "http://127.0.0.1:8765/announce";

        [SettingDisplayName("Callouts file")]
        public string CalloutsFile { get; set; } = @"%LOCALAPPDATA%\ZW-ShipsComputer\callouts.json";

        [SettingDisplayName("Urgent: speak even in quiet hours")]
        public bool Urgent { get; set; } = false;
    }

    /// <summary>The dropdowns' entries (Observatory shows them A-Z, so a number leads where order matters) and their meaning.</summary>
    public static class Choices
    {
        public static readonly string[] Whisper = { "1 · never", "2 · always", "3 · during set hours", "4 · silent during set hours" };
        public static readonly string[] Times = Enumerable.Range(0, 48).Select(i => $"{i / 2:00}:{i % 2 * 30:00}").ToArray();
        public static readonly string[] Moods = { "None", "Happy", "Surprised", "Dramatic", "Narration", "Sarcastic", "Angry", "Fear" };
        public static readonly string[] Strength = { "0 · off", "1 · once", "2 · every sentence", "3 · every sentence, exclaimed" };
        public static readonly string[] Pause = { "0 · none", "1 · short (¼ s)", "2 · medium (½ s)", "3 · long (1 s)" };
        public static readonly string[] Variety = { "1 · calm", "2 · normal", "3 · lively" };
        public static readonly string[] Alarms = { "warm", "deep", "pulse", "bells" };
        static readonly Dictionary<string, string> voiceIds = new Dictionary<string, string>
        { ["Nicole (acted)"] = "c:nicole", ["Nicole (plain, CPU)"] = "k:af_nicole" };

        public static Dictionary<string, object> Of(string[] keys) => keys.ToDictionary(k => k, k => (object)k);
        static int Lead(string s, int fallback) => !string.IsNullOrEmpty(s) && char.IsDigit(s[0]) ? s[0] - '0' : fallback;
        public static int WhisperMode(NicoleSettings s) => Math.Clamp(Lead(s.WhisperChoice, 1), 1, 4);
        public static string Mood(NicoleSettings s) =>
            string.IsNullOrWhiteSpace(s.MoodChoice) || s.MoodChoice == "None" ? "" : s.MoodChoice.ToLowerInvariant();
        public static int StrengthOf(NicoleSettings s) => Math.Clamp(Lead(s.StrengthChoice, 1), 0, 3);
        public static int PauseMs(NicoleSettings s) => new[] { 0, 250, 500, 1000 }[Math.Clamp(Lead(s.PauseChoice, 0), 0, 3)];
        public static double Temperature(NicoleSettings s) => new[] { 0.8, 0.65, 0.8, 0.95 }[Math.Clamp(Lead(s.VarietyChoice, 2), 1, 3)];
        public static string Alarm(NicoleSettings s) => Alarms.Contains(s.AlarmChoice) ? s.AlarmChoice : "warm";

        /// <summary>The voices: asked of the speak box when the settings window opens; the two Nicoles when it can't answer.</summary>
        public static Dictionary<string, object> Voices(NicoleSettings s)
        {
            var h = Net.GetJson(Net.Url(s.Endpoint, "/voices"), 800);
            if (h.HasValue && h.Value.TryGetProperty("voices", out var arr) && arr.ValueKind == JsonValueKind.Array)
                foreach (var v in arr.EnumerateArray())
                {
                    string id = v.GetString();
                    if (id != null && id.StartsWith("c:") && id.Length > 2)
                        lock (voiceIds) voiceIds[char.ToUpper(id[2]) + id.Substring(3) + " (acted)"] = id;
                }
            lock (voiceIds)
            {
                if (!string.IsNullOrWhiteSpace(s.VoiceChoice) && !voiceIds.ContainsKey(s.VoiceChoice)) voiceIds[s.VoiceChoice] = s.VoiceChoice;
                return voiceIds.ToDictionary(k => k.Key, k => (object)k.Value);
            }
        }

        public static string VoiceId(NicoleSettings s)
        {
            lock (voiceIds)
                if (s.VoiceChoice != null && voiceIds.TryGetValue(s.VoiceChoice, out var id)) return id;
            return s.VoiceChoice != null && s.VoiceChoice.Contains(':') ? s.VoiceChoice : "c:nicole";
        }
    }

    public class Callout
    {
        public string Match { get; set; }
        public List<string> All { get; set; }
        public List<string> Not { get; set; }
        public bool? Urgent { get; set; }
        public JsonElement Alarm { get; set; }
        public string Say { get; set; }
        public string Mood { get; set; }
        public int? Intensity { get; set; }
        public string Voice { get; set; }
        public int? Pause_ms { get; set; }
    }

    public class NicoleNotifier : IObservatoryNotifier, IObservatoryWorker
    {
        static readonly JsonSerializerOptions JsonIn = new JsonSerializerOptions
        { PropertyNameCaseInsensitive = true, ReadCommentHandling = JsonCommentHandling.Skip, AllowTrailingCommas = true };
        static readonly object LogLock = new object();
        static readonly string Home = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "ZW-ShipsComputer");
        const string Example = "[\n {\"match\": \"Stratum Tectonicas\", \"not\": [\"possible\"], \"say\": \"{prefix} Stratum Tectonicas confirmed! [gasp] That is the big money, captain!\", \"mood\": \"surprised\", \"intensity\": 3, \"urgent\": true, \"alarm\": \"pulse\"},\n {\"match\": \"Stratum Tectonicas\", \"say\": \"{prefix} [gasp] Possible Stratum Tectonicas down there. Worth a look.\", \"mood\": \"surprised\", \"intensity\": 1, \"urgent\": true}\n]\n";
        NicoleSettings settings = new NicoleSettings();
        PluginUI ui;
        List<Callout> callouts = new List<Callout>();
        string calloutsPath = "";
        DateTime calloutsStamp = DateTime.MinValue;

        public NicoleNotifier()
        {
            settings.Test = TestPlain;
            NicoleState.Notifier = this;
        }

        public AboutInfo AboutInfo => new AboutInfo
        {
            FullName = "Nicole (ship's computer)",
            ShortName = "Nicole",
            Description = "Speaks every Observatory notice in Nicole's voice through the ZW Ship's Computer; its tab shows whether she is reachable and follows every line.",
            AuthorName = "Claudia & Rook",
        };
        public string Name => "Nicole (ship's computer)";
        public string ShortName => "Nicole";
        public string Version => "0.5.2";
        public PluginUI PluginUI => ui ??= new PluginUI(PluginUI.UIType.Panel, new StatusPanel());
        public object Settings
        {
            get => settings;
            set
            {
                if (value is NicoleSettings s)
                {
                    s.Test = settings.Test;
                    settings = s;
                    NicoleState.HealthUrl = Net.Url(settings.Endpoint, "/health");
                }
            }
        }
        public bool OverrideAudioNotifications => true;
        public bool OverridePopupNotifications => false;

        public void Load(IObservatoryCore observatoryCore)
        {
            NicoleState.HealthUrl = Net.Url(settings.Endpoint, "/health");
            NicoleState.StartPolling();
            CheckCallouts();
            if (settings.AutoStart) StartKit();
        }

        public void JournalEvent<TJournal>(TJournal journal) where TJournal : JournalBase { }

        public void OnNotificationEvent(NotificationArgs args) => Handle(args?.Title ?? "", args?.Detail ?? "", false);
        public void UpdateNotification(NotificationArgs args) { }
        public void CancelNotification(Guid guid) { }

        // ---- the buttons (settings and the Nicole tab)
        public void TestPlain()
        {
            if (Debounced("test", "Test")) return;
            _ = Run("Test", "Commander. [chuckle] Nicole here. Observatory link is green.", true, null, "");
        }
        public void TestFind(bool confirmed)
        {
            if (Debounced(confirmed ? "confirmed" : "possible", confirmed ? "Test: a confirmed find" : "Test: a possible find")) return;
            Handle("Stratum Tectonicas", confirmed ? "Confirmed: scan complete" : "Possible biological signal on this planet", true);
        }

        static readonly Dictionary<string, DateTime> lastPress = new Dictionary<string, DateTime>();

        // a button pressed again within 3 s is ignored, and the tab says so (his test of 26 Nov 2026: spamming Test)
        static bool Debounced(string key, string what)
        {
            lock (lastPress)
            {
                var now = DateTime.Now;
                if (lastPress.TryGetValue(key, out var t) && (now - t).TotalSeconds < 3)
                {
                    NicoleState.Add(what, "").Set("ignored: pressed again within 3 s");
                    return true;
                }
                lastPress[key] = now;
                return false;
            }
        }
        public void CheckCallouts() => MatchCallout("", out _);
        public void StartNow()
        {
            var a = NicoleState.Add("Start the ship's computer", "");
            if (NicoleState.BoxUp) { a.Set("already running"); return; }
            if (!KitInstalled()) { a.Set("no kit installed on this PC: start your speak box yourself"); return; }
            a.Set(StartKit() ? "starting (about a minute the first time)" : "could not start it");
        }
        public void OpenCallouts()
        {
            string p = CalloutsPath();
            try
            {
                if (!File.Exists(p))
                {
                    Directory.CreateDirectory(Path.GetDirectoryName(p));
                    File.WriteAllText(p, Example, new UTF8Encoding(false));
                }
                Process.Start(new ProcessStartInfo("notepad.exe", "\"" + p + "\"") { UseShellExecute = false });
            }
            catch (Exception e) { NicoleState.Add("Open callouts file", "").Set("could not open " + p + ": " + e.Message); }
        }
        public void OpenNoticeLog()
        {
            string p = Path.Combine(Home, "notices.jsonl");
            if (!File.Exists(p)) { NicoleState.Add("Open notice log", "").Set("no notices logged yet"); return; }
            try { Process.Start(new ProcessStartInfo("notepad.exe", "\"" + p + "\"") { UseShellExecute = false }); }
            catch (Exception e) { NicoleState.Add("Open notice log", "").Set("could not open it: " + e.Message); }
        }
        /// <summary>One block to copy and hand back: the speak box's report plus the plugin's own part (no notice text
        /// beyond titles of the last activities).</summary>
        public void CopyReport()
        {
            var sb = new StringBuilder();
            string box = null;
            try { box = Task.Run(() => Net.Http.GetStringAsync(Net.Url(settings.Endpoint, "/diag/report"))).Result; } catch { }
            sb.AppendLine(box ?? "speak box report: not available (the ship's computer is not answering, or it is an older version)");
            sb.AppendLine("--- Observatory plugin");
            sb.AppendLine($"plugin {Version} | Observatory process {Environment.ProcessId} | {Environment.OSVersion}");
            sb.AppendLine($"ship's computer: {NicoleState.BoxText} | {NicoleState.BoxPlain}");
            sb.AppendLine("callouts: " + NicoleState.CalloutsText);
            sb.AppendLine($"settings: voice {settings.VoiceChoice} ({Choices.VoiceId(settings)}) | whisper {settings.WhisperChoice} {settings.FromChoice}-{settings.UntilChoice} | mood {settings.MoodChoice} {settings.StrengthChoice} | pause {settings.PauseChoice} | variety {settings.VarietyChoice} | casual {settings.Casual} | alarm {settings.AlarmChoice} | notice log {settings.NoticeLog} | Windows fallback {settings.WindowsFallback} | address {settings.Endpoint} | kit installed {KitInstalled()}");
            sb.AppendLine("activity (newest first):");
            foreach (var a in NicoleState.Snapshot().Take(20)) sb.AppendLine($"  {a.Time:HH:mm:ss} | {a.What} | {a.Rule} | {a.Stage}");
            sb.AppendLine("(end of plugin part)");
            var row = NicoleState.Add("Copy diagnostic report", "");
            try
            {
                System.Windows.Forms.Clipboard.SetText(sb.ToString());
                row.Set($"copied ({sb.ToString().Split('\n').Length} lines): paste it to whoever helps you");
            }
            catch (Exception e) { row.Set("could not copy: " + Short(e.Message)); }
        }

        public void OpenGuide()
        {
            try { Process.Start(new ProcessStartInfo("https://github.com/STREALOK/ZW-Ships_Computer#readme") { UseShellExecute = true }); }
            catch { }
        }

        string CalloutsPath() => Environment.ExpandEnvironmentVariables(settings.CalloutsFile ?? "");

        void Handle(string title, string detail, bool test)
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
            string what = test ? "Test: " + (detail.StartsWith("Confirmed") ? "a confirmed find" : "a possible find") : title;
            if (!string.IsNullOrWhiteSpace(text))
                _ = Run(what, text, settings.Urgent || (rule?.Urgent ?? false), rule, index >= 0 ? "rule " + (index + 1) : "no rule");
        }

        /// <summary>Sends one line and follows it: reachable? queued? spoken? Every stage lands on the Nicole tab.</summary>
        async Task Run(string what, string text, bool urgent, Callout rule, string ruleLabel)
        {
            var a = NicoleState.Add(what, ruleLabel);
            try
            {
                int mode = Choices.WhisperMode(settings);
                bool inHours = (mode == 3 || mode == 4) && InWindow(DateTime.Now, settings.FromChoice, settings.UntilChoice);
                if (inHours && mode == 4 && !urgent) { a.Set("silent: inside the set hours (Whisper setting)"); return; }
                a.Set("checking the ship's computer");
                if (!await NicoleState.Poll())
                {
                    if (KitInstalled())
                    {
                        a.Set("not reachable: starting the ship's computer");
                        StartKit();
                        for (int i = 0; i < 90 && !await NicoleState.Poll(); i++) await Task.Delay(1000);
                    }
                    if (!NicoleState.BoxUp)
                    {
                        if (settings.WindowsFallback) { a.Set("not reachable: Windows' voice is speaking it"); a.Set(await SpeakWindowsAsync(text)); }
                        else a.Set("not reachable: not spoken (Windows' voice fallback is off)");
                        return;
                    }
                }
                object alarm = AlarmOf(rule);
                if (alarm is bool yes && yes) alarm = Choices.Alarm(settings);
                var body = new Dictionary<string, object>
                {
                    ["text"] = text.Trim(),
                    // in its own whisper hours the plugin speaks past the speak box's quiet-hours hold, softly
                    ["priority"] = (urgent || inHours) ? "high" : "normal",
                    ["voice"] = string.IsNullOrWhiteSpace(rule?.Voice) ? Choices.VoiceId(settings) : rule.Voice,
                    ["whisper"] = mode == 2 || (mode == 3 && inHours),
                    ["mood"] = string.IsNullOrWhiteSpace(rule?.Mood) ? Choices.Mood(settings) : rule.Mood,
                    ["intensity"] = rule?.Intensity ?? Choices.StrengthOf(settings),
                    ["pause_ms"] = rule?.Pause_ms ?? Choices.PauseMs(settings),
                    ["pace"] = settings.Casual ? "casual" : "steady",
                    ["temperature"] = Choices.Temperature(settings),
                    ["alarm"] = alarm,
                };
                a.Set("sent");
                // the content type rides on the content object, never on the request headers
                var resp = await Net.Http.PostAsync(settings.Endpoint, new StringContent(JsonSerializer.Serialize(body), Encoding.UTF8, "application/json"));
                string raw = await resp.Content.ReadAsStringAsync();
                if (!resp.IsSuccessStatusCode) { a.Set($"refused by the speak box ({(int)resp.StatusCode}): {Short(raw)}"); return; }
                var j = JsonDocument.Parse(raw).RootElement;
                if (!j.TryGetProperty("id", out var idEl) || idEl.ValueKind != JsonValueKind.Number)
                {
                    a.Set("not queued: " + Explain(j, raw));
                    return;
                }
                long id = idEl.GetInt64();
                a.Set($"queued as line {id}");
                var t0 = DateTime.Now;
                while ((DateTime.Now - t0).TotalSeconds < 120)
                {
                    await Task.Delay(1000);
                    var h = await Net.GetJsonAsync(NicoleState.HealthUrl, 2000);
                    if (h == null) { a.Set($"queued as line {id}; the ship's computer stopped answering"); continue; }
                    if (h.Value.TryGetProperty("spoken", out var sp) && sp.ValueKind == JsonValueKind.Array)
                        foreach (var e in sp.EnumerateArray())
                            if (e.TryGetProperty("id", out var eid) && eid.ValueKind == JsonValueKind.Number && eid.GetInt64() == id)
                            {
                                if (e.TryGetProperty("error", out var err) && err.ValueKind == JsonValueKind.String)
                                { a.Set("failed inside the speak box: " + Short(err.GetString())); return; }
                                if (e.TryGetProperty("skipped", out var sk) && sk.ValueKind == JsonValueKind.True)
                                { a.Set("skipped (Skip was pressed)"); return; }
                                double secs = e.TryGetProperty("done_ms", out var dm) && dm.ValueKind == JsonValueKind.Number ? dm.GetDouble() / 1000 : (DateTime.Now - t0).TotalSeconds;
                                a.Set($"spoken, done {secs:0.0} s after it was queued");
                                return;
                            }
                    // his own speak box reports Nicole's queue as computer_queue (its "queue" is the stream's); the kit's is "queue"
                    string q = h.Value.TryGetProperty("computer_queue", out var cq) && cq.ValueKind == JsonValueKind.Number ? cq.ToString()
                        : h.Value.TryGetProperty("queue", out var qq) ? qq.ToString() : "?";
                    bool busy = (h.Value.TryGetProperty("computer_busy", out var cb) && cb.ValueKind == JsonValueKind.True)
                        || (!h.Value.TryGetProperty("computer_busy", out _) && h.Value.TryGetProperty("busy", out var bz) && bz.ValueKind == JsonValueKind.True);
                    a.Set($"queued as line {id}; waiting (queue {q}{(busy ? ", speaking another line" : "")})");
                }
                a.Set($"line {id} still not spoken after 2 minutes: check the speak box");
            }
            catch (Exception e) { a.Set("error: " + e.GetType().Name + ": " + Short(e.Message)); }
        }

        static string Explain(JsonElement j, string raw)
        {
            if (j.TryGetProperty("held", out _)) return "held for the speak box's quiet hours (told in its morning brief)";
            if (j.TryGetProperty("skipped", out var s)) return "skipped by the speak box (" + s + ")";
            if (j.TryGetProperty("why", out var w)) return "skipped by the speak box (" + w + ")";
            if (j.TryGetProperty("chime_only", out _)) return "stream mode: only the chime played";
            return "the speak box answered " + Short(raw) + " (an older speak box? restart it to follow lines)";
        }

        static string Short(string s) => s == null ? "" : (s.Length > 160 ? s.Substring(0, 160) + "…" : s);

        static readonly SemaphoreSlim WinVoice = new SemaphoreSlim(1, 1);
        static int winWaiting;

        /// <summary>The contingency voice: Windows' own SAPI voice, tags left out, one line at a time, three at most
        /// waiting; returns what happened, for the line's row on the Nicole tab.</summary>
        static async Task<string> SpeakWindowsAsync(string text)
        {
            if (Interlocked.Increment(ref winWaiting) > 3)
            {
                Interlocked.Decrement(ref winWaiting);
                return "not reachable, and not spoken: Windows' voice already has 3 lines waiting";
            }
            await WinVoice.WaitAsync();
            try
            {
                string plain = Regex.Replace(text, @"\[[A-Za-z ]{2,20}\]", " ").Trim();
                await Task.Run(() =>
                {
                    var t = Type.GetTypeFromProgID("SAPI.SpVoice") ?? throw new InvalidOperationException("this PC has no Windows voice");
                    dynamic v = Activator.CreateInstance(t);
                    v.Speak(plain, 0);
                });
                return "not reachable: spoken by Windows' voice instead";
            }
            catch (Exception e) { return "not reachable, and Windows' voice failed: " + Short(e.Message); }
            finally
            {
                WinVoice.Release();
                Interlocked.Decrement(ref winWaiting);
            }
        }

        bool KitInstalled()
        {
            try
            {
                string home = Path.Combine(Home, "home.txt");
                if (!File.Exists(home)) return false;
                string kit = File.ReadAllText(home).Trim();
                return File.Exists(Path.Combine(kit, "runtime", "venv", "Scripts", "pythonw.exe")) && File.Exists(Path.Combine(kit, "app", "start.py"));
            }
            catch { return false; }
        }

        // Starts the kit's ship's computer, passing Observatory's own process id so it stops when Observatory closes.
        // Returns true only when it started one now; false when no kit is installed or a computer already answers.
        bool StartKit()
        {
            try
            {
                if (!KitInstalled() || PortAnswers(new Uri(settings.Endpoint).Port)) return false;
                string kit = File.ReadAllText(Path.Combine(Home, "home.txt")).Trim();
                var psi = new ProcessStartInfo(Path.Combine(kit, "runtime", "venv", "Scripts", "pythonw.exe"))
                { UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = kit };
                psi.ArgumentList.Add(Path.Combine(kit, "app", "start.py"));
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

        /// <summary>The callouts file is read again whenever it changes, shared (another program may be writing it), with
        /// one retry; when it can't be read, the reason goes to the Nicole tab and the notice log, never into silence.</summary>
        Callout MatchCallout(string haystack, out int index)
        {
            index = -1;
            string path = "";
            try
            {
                path = CalloutsPath();
                if (string.IsNullOrWhiteSpace(path)) { NicoleState.SetCallouts("no callouts file set (Advanced)"); return null; }
                if (!File.Exists(path)) { NicoleState.SetCallouts("no file at " + path + " (Open callouts file makes one)"); return null; }
                DateTime stamp = File.GetLastWriteTimeUtc(path);
                if (path != calloutsPath || stamp != calloutsStamp)
                {
                    callouts = JsonSerializer.Deserialize<List<Callout>>(ReadShared(path), JsonIn) ?? new List<Callout>();
                    calloutsPath = path;
                    calloutsStamp = stamp;
                    NicoleState.SetCallouts($"{callouts.Count} rules from {path} (read at {DateTime.Now:HH:mm:ss})");
                }
                for (int i = 0; i < callouts.Count; i++)
                    if (Fits(callouts[i], haystack)) { index = i; return callouts[i]; }
            }
            catch (Exception e)
            {
                calloutsPath = "";
                NicoleState.SetCallouts($"could not read {path}: {e.GetType().Name}: {Short(e.Message)}");
            }
            return null;
        }

        static string ReadShared(string path)
        {
            for (int attempt = 0; ; attempt++)
            {
                try
                {
                    using var fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
                    using var sr = new StreamReader(fs, Encoding.UTF8, true);
                    return sr.ReadToEnd();
                }
                catch (IOException) when (attempt < 2) { Thread.Sleep(200); }
            }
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

        // one JSON line per notice heard: time, title, detail, the rule that fit (1-based) or none, test or not, and
        // the callouts file's state at that moment
        void LogNotice(string title, string detail, int index, Callout rule, bool test)
        {
            if (!settings.NoticeLog) return;
            try
            {
                Directory.CreateDirectory(Home);
                string p = Path.Combine(Home, "notices.jsonl");
                string line = JsonSerializer.Serialize(new Dictionary<string, object>
                {
                    ["ts"] = DateTime.Now.ToString("yyyy-MM-ddTHH:mm:sszzz"),
                    ["title"] = title,
                    ["detail"] = detail,
                    ["rule"] = index >= 0 ? index + 1 : null,
                    ["match"] = rule?.Match,
                    ["test"] = test,
                    ["callouts"] = NicoleState.CalloutsText,
                });
                lock (LogLock)
                {
                    if (File.Exists(p) && new FileInfo(p).Length > 1_000_000) File.Move(p, Path.Combine(Home, "notices.old.jsonl"), true);
                    File.AppendAllText(p, line + "\n", new UTF8Encoding(false));
                }
            }
            catch { }
        }

        // "alarm": true rings the everyday bell (the Alarm sound setting); a sound name (warm, deep, pulse, bells) rings that one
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
    }
}
