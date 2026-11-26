// NicoleStatus - the "Nicole" tab in Observatory's main window: is the ship's computer reachable, did the callouts file
// load (and if not, why), and every line sent, followed until it is spoken or until it is clear where it stopped.
// Made by Rook and Claudia, 2026. MIT licence.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Linq;
using System.Net.Http;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace ObservatoryNicole
{
    /// <summary>One line sent, and how far it got.</summary>
    public class Activity
    {
        public DateTime Time = DateTime.Now;
        public string What = "";
        public string Rule = "";
        public string Stage = "";

        public void Set(string stage)
        {
            Stage = stage;
            NicoleState.Touch();
        }
    }

    /// <summary>Shared by the notifier and its status tab (they are one plugin instance in Observatory).</summary>
    public static class NicoleState
    {
        static readonly object gate = new object();
        static readonly List<Activity> items = new List<Activity>();
        static System.Threading.Timer timer;
        public static string HealthUrl = "http://127.0.0.1:8765/health";
        public static bool BoxUp;
        public static string BoxText = "not checked yet";
        public static DateTime? LastAnswer;
        public static string CalloutsText = "not read yet";
        public static string BoxPlain = "";
        public static NicoleNotifier Notifier;
        public static event Action Changed;

        public static void Touch()
        {
            try { Changed?.Invoke(); } catch { }
        }

        public static Activity Add(string what, string rule)
        {
            var a = new Activity { What = what, Rule = rule, Stage = "starting" };
            lock (gate)
            {
                items.Insert(0, a);
                if (items.Count > 50) items.RemoveAt(items.Count - 1);
            }
            Touch();
            return a;
        }

        public static List<Activity> Snapshot()
        {
            lock (gate) return items.ToList();
        }

        public static void SetCallouts(string text)
        {
            if (text == CalloutsText) return;
            CalloutsText = text;
            Touch();
        }

        public static void StartPolling()
        {
            if (timer == null) timer = new System.Threading.Timer(_ => { _ = Poll(); }, null, 0, 10000);
        }

        /// <summary>GET /health: connected (with what the box says about itself), or not reachable.</summary>
        public static async Task<bool> Poll()
        {
            var h = await Net.GetJsonAsync(HealthUrl, 2000);
            if (h == null)
            {
                BoxUp = false;
                BoxText = "not reachable" + (LastAnswer.HasValue ? $" (last answered at {LastAnswer:HH:mm:ss})" : "");
            }
            else
            {
                BoxUp = true;
                LastAnswer = DateTime.Now;
                var j = h.Value;
                var bits = new List<string>();
                if (j.TryGetProperty("voice", out var v)) bits.Add("voice " + v);
                if (j.TryGetProperty("voices", out var vs)) bits.Add(vs + " voices");
                if (j.TryGetProperty("queue", out var q)) bits.Add("queue " + q);
                if (j.TryGetProperty("busy", out var b) && b.ValueKind == JsonValueKind.True) bits.Add("speaking now");
                BoxText = "connected" + (bits.Count > 0 ? " · " + string.Join(" · ", bits) : "");
                // the box's own verdict in plain words (ready, slow, stuck) and the minimum it measured; an older box has none
                var d = await Net.GetJsonAsync(HealthUrl.Replace("/health", "/diag"), 2000);
                BoxPlain = d.HasValue && d.Value.TryGetProperty("plain", out var p) ? p.GetString()
                    + (d.Value.TryGetProperty("minimum", out var m) && m.ValueKind == JsonValueKind.String && m.GetString().Length > 0 ? " (" + m.GetString() + ")" : "")
                    : "";
            }
            Touch();
            return BoxUp;
        }
    }

    /// <summary>Small HTTP helpers on one shared client (127.0.0.1 only).</summary>
    public static class Net
    {
        public static readonly HttpClient Http = new HttpClient { Timeout = TimeSpan.FromSeconds(10) };

        public static string Url(string endpoint, string path)
        {
            try
            {
                var u = new Uri(endpoint);
                return $"{u.Scheme}://{u.Authority}{path}";
            }
            catch { return "http://127.0.0.1:8765" + path; }
        }

        public static async Task<JsonElement?> GetJsonAsync(string url, int timeoutMs)
        {
            try
            {
                using var cts = new CancellationTokenSource(timeoutMs);
                string s = await Http.GetStringAsync(url, cts.Token).ConfigureAwait(false);
                return JsonDocument.Parse(s).RootElement.Clone();
            }
            catch { return null; }
        }

        public static JsonElement? GetJson(string url, int timeoutMs)
        {
            try { return Task.Run(() => GetJsonAsync(url, timeoutMs)).Result; }
            catch { return null; }
        }
    }

    /// <summary>The tab: a status line, the callouts line, buttons, and the activity list.</summary>
    public class StatusPanel : Panel
    {
        readonly Label conn = new Label { AutoSize = true, Padding = new Padding(4, 8, 4, 2) };
        readonly Label boxPlain = new Label { AutoSize = true, Padding = new Padding(4, 0, 4, 2) };
        readonly Label callouts = new Label { AutoSize = true, Padding = new Padding(4, 2, 4, 6) };
        readonly ListView list = new ListView
        {
            Dock = DockStyle.Fill, View = View.Details, FullRowSelect = true, HeaderStyle = ColumnHeaderStyle.Nonclickable,
        };
        int pending;

        public StatusPanel()
        {
            Dock = DockStyle.Fill;
            conn.Font = new Font(conn.Font.FontFamily, conn.Font.Size + 1, FontStyle.Bold);
            var buttons = new FlowLayoutPanel { AutoSize = true, Dock = DockStyle.Fill, WrapContents = true };
            buttons.Controls.Add(MakeButton("Test", () => NicoleState.Notifier?.TestPlain()));
            buttons.Controls.Add(MakeButton("Test a possible find", () => NicoleState.Notifier?.TestFind(false)));
            buttons.Controls.Add(MakeButton("Test a confirmed find", () => NicoleState.Notifier?.TestFind(true)));
            buttons.Controls.Add(MakeButton("Start the ship's computer", () => NicoleState.Notifier?.StartNow()));
            buttons.Controls.Add(MakeButton("Check now", () => { _ = NicoleState.Poll(); NicoleState.Notifier?.CheckCallouts(); }));
            buttons.Controls.Add(MakeButton("Open callouts file", () => NicoleState.Notifier?.OpenCallouts()));
            buttons.Controls.Add(MakeButton("Open notice log", () => NicoleState.Notifier?.OpenNoticeLog()));
            buttons.Controls.Add(MakeButton("How to use", () => NicoleState.Notifier?.OpenGuide()));
            buttons.Controls.Add(MakeButton("Copy diagnostic report", () => NicoleState.Notifier?.CopyReport()));
            list.Columns.Add("Time", 80);
            list.Columns.Add("What", 260);
            list.Columns.Add("Rule", 70);
            list.Columns.Add("How far it got", 520);
            var table = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 5 };
            table.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            table.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            table.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            table.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            table.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            table.Controls.Add(conn, 0, 0);
            table.Controls.Add(boxPlain, 0, 1);
            table.Controls.Add(callouts, 0, 2);
            table.Controls.Add(buttons, 0, 3);
            table.Controls.Add(list, 0, 4);
            Controls.Add(table);
            NicoleState.Changed += Redraw;
            HandleCreated += (s, e) => Redraw();
        }

        static Button MakeButton(string text, Action act)
        {
            var b = new Button { Text = text, AutoSize = true, FlatStyle = FlatStyle.Flat, Margin = new Padding(4) };
            b.Click += (s, e) => { try { act(); } catch { } };
            return b;
        }

        void Redraw()
        {
            if (!IsHandleCreated || IsDisposed) return;
            if (Interlocked.Exchange(ref pending, 1) == 1) return;
            try
            {
                BeginInvoke(new Action(() =>
                {
                    pending = 0;
                    conn.Text = (NicoleState.BoxUp ? "● Ship's computer: " : "○ Ship's computer: ") + NicoleState.BoxText;
                    conn.ForeColor = NicoleState.BoxUp ? Color.LimeGreen : Color.OrangeRed;
                    boxPlain.Text = NicoleState.BoxPlain;
                    callouts.Text = "Callouts: " + NicoleState.CalloutsText;
                    list.BeginUpdate();
                    list.Items.Clear();
                    foreach (var a in NicoleState.Snapshot())
                        list.Items.Add(new ListViewItem(new[] { a.Time.ToString("HH:mm:ss"), a.What, a.Rule, a.Stage }));
                    list.EndUpdate();
                }));
            }
            catch { pending = 0; }
        }
    }
}
