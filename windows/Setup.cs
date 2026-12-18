using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;

sealed class Setup : Form
{
    readonly string directory;
    readonly TextBox details = new TextBox(), fingerprint = new TextBox(), result = new TextBox();
    readonly FlowLayoutPanel layout = new FlowLayoutPanel();
    readonly Action turnOff;
    internal string InstallerPath { get; private set; }
    const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
    const string StartupName = "PairLatch";

    public Setup(string directory, Action turnOff)
    {
        this.directory = directory;
        this.turnOff = turnOff;
        Text = "PairLatch setup";
        StartPosition = FormStartPosition.CenterParent;
        ClientSize = new Size(540, 465);
        AutoScaleMode = AutoScaleMode.Font;
        layout.Dock = DockStyle.Fill;
        layout.FlowDirection = FlowDirection.TopDown;
        layout.WrapContents = false;
        layout.AutoScroll = true;
        layout.Padding = new Padding(14);
        Controls.Add(layout);
        AddLabel("1. Open Setup on the Mac. Paste its pairing details here.");
        details.Multiline = true;
        details.Size = new Size(490, 60);
        details.MaxLength = 2048;
        layout.Controls.Add(details);
        AddLabel("2. Compare the fingerprint directly on the Mac and enter it here.");
        fingerprint.Width = 490;
        fingerprint.MaxLength = 64;
        layout.Controls.Add(fingerprint);
        AddButton("Verify and create transfer key", "pair");
        AddLabel("3. Install this public key with the Mac exchange-only setup.");
        var instructions = new LinkLabel() { Text = "Exchange-only SFTP setup", AutoSize = true };
        instructions.LinkClicked += delegate
        {
            Process.Start(new ProcessStartInfo {
                FileName = "https://github.com/Jemman123/PairLatch/blob/v1.0.0-rc.2/SETUP.md#exchange-only-sftp-on-macos",
                UseShellExecute = true
            });
        };
        layout.Controls.Add(instructions);
        result.Multiline = true;
        result.ReadOnly = true;
        result.ScrollBars = ScrollBars.Vertical;
        result.Size = new Size(490, 75);
        layout.Controls.Add(result);
        AddButton("Check connection", "check");
        AddButton("Unpair this PC", "unpair");
        var startup = new CheckBox() { Text = "Open PairLatch at Windows sign-in", AutoSize = true };
        using (var key = Registry.CurrentUser.OpenSubKey(RunKey))
            startup.Checked = key != null && (key.GetValue(StartupName) as string) == StartupCommand;
        startup.Click += delegate
        {
            try
            {
                using (var key = Registry.CurrentUser.CreateSubKey(RunKey))
                {
                    var existing = key.GetValue(StartupName) as string;
                    if (existing != null && existing != StartupCommand)
                        throw new InvalidOperationException();
                    if (startup.Checked)
                        key.SetValue(StartupName, StartupCommand);
                    else
                        key.DeleteValue(StartupName, false);
                }
            }
            catch
            {
                startup.Checked = !startup.Checked;
                result.Text = "Could not change the startup entry. Check Windows Startup Apps.";
            }
        };
        layout.Controls.Add(startup);
        var update = new Button() { Text = "Check for updates", AutoSize = true };
        update.Click += async delegate
        {
            layout.Enabled = false;
            result.Text = "Checking for updates…";
            try
            {
                var version = (AssemblyInformationalVersionAttribute)Attribute.GetCustomAttribute(
                    typeof(Setup).Assembly, typeof(AssemblyInformationalVersionAttribute));
                using (var helper = Process.Start(new ProcessStartInfo
                {
                    FileName = PanelApp.RuntimePython(directory),
                    Arguments = "-I \"" + Path.Combine(directory, "update.py") + "\" v" + version.InformationalVersion,
                    WorkingDirectory = directory,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                    StandardOutputEncoding = Encoding.UTF8,
                    StandardErrorEncoding = Encoding.UTF8
                }))
                {
                    var output = helper.StandardOutput.ReadToEndAsync();
                    var errors = helper.StandardError.ReadToEndAsync();
                    await Task.Run(() => helper.WaitForExit());
                    string path = (await output).Trim();
                    if (helper.ExitCode != 0)
                        result.Text = (await errors).Trim();
                    else if (File.Exists(path))
                    {
                        if (MessageBox.Show(this, "The update is verified. Install it now? PairLatch will pause transfers.",
                            "PairLatch update", MessageBoxButtons.YesNo) == DialogResult.Yes)
                            InstallerPath = path;
                        else
                            result.Text = "Update verified. Install it later using this file.\r\n" + path;
                    }
                    else
                        result.Text = path;
                }
            }
            catch { result.Text = "The updater could not start."; }
            finally { layout.Enabled = true; }
            if (InstallerPath != null)
                Close();
        };
        layout.Controls.Add(update);
        FormClosing += delegate(object sender, FormClosingEventArgs e) { e.Cancel = !layout.Enabled; };
    }

    public static string StartupCommand { get { return "\"" + Application.ExecutablePath + "\" --background"; } }

    void AddLabel(string text)
    {
        layout.Controls.Add(new Label() { Text = text, AutoSize = true });
    }

    void AddButton(string label, string action)
    {
        var button = new Button() { Text = label, AutoSize = true };
        button.Click += async delegate
        {
            if (action == "unpair")
            {
                if (MessageBox.Show(this, "Stop transfers and forget the saved Mac on this PC?",
                    "Unpair", MessageBoxButtons.YesNo) != DialogResult.Yes)
                    return;
                turnOff();
            }
            if (action == "pair")
                turnOff();
            string request = new JavaScriptSerializer().Serialize(new {
                action = action, details = details.Text, fingerprint = fingerprint.Text
            });
            layout.Enabled = false;
            result.Text = "Working…";
            try { result.Text = await Task.Run(() => Run(request)); }
            catch { result.Text = "The setup helper is unavailable. Run the Windows setup script."; }
            finally { layout.Enabled = true; }
        };
        layout.Controls.Add(button);
    }

    string Run(string request)
    {
        using (var process = Process.Start(new ProcessStartInfo {
            FileName = PanelApp.RuntimePython(directory),
            Arguments = "-B -I \"" + Path.Combine(directory, "pairing.py") + "\"",
            WorkingDirectory = directory, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true,
            StandardOutputEncoding = Encoding.UTF8
        }))
        {
            process.StandardInput.WriteLine(request);
            process.StandardInput.Close();
            var response = process.StandardOutput.ReadToEndAsync();
            if (!process.WaitForExit(60000))
            {
                process.Kill();
                return "Connection check timed out.";
            }
            return process.ExitCode == 0 ? response.GetAwaiter().GetResult().Trim()
                                         : "Setup could not finish. Check the helper installation.";
        }
    }
}
