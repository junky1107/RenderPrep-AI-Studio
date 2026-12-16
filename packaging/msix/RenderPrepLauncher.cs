using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("RenderPrep AI Studio")]
[assembly: AssemblyDescription("Offline 4K/8K AI Upscaler, Smart Eraser & 3D Material Studio")]
[assembly: AssemblyCompany("Mikan 888")]
[assembly: AssemblyProduct("RenderPrep AI Studio")]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

namespace RenderPrepLauncher {
    internal static class Program {
        [STAThread]
        private static int Main(string[] args) {
            try {
                string baseDir = AppDomain.CurrentDomain.BaseDirectory;
                string pythonw = Path.Combine(baseDir, "python_embeded", "pythonw.exe");
                if (!File.Exists(pythonw)) {
                    MessageBox.Show(
                        "Missing runtime file:\n" + pythonw,
                        "RenderPrep AI Studio",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error
                    );
                    return 1;
                }

                var psi = new ProcessStartInfo();
                psi.FileName = pythonw;
                psi.Arguments = "-m app.desktop_launcher";
                psi.WorkingDirectory = baseDir;
                psi.UseShellExecute = false;
                psi.CreateNoWindow = true;
                psi.EnvironmentVariables["PYTHONPATH"] = baseDir;

                Process.Start(psi);
                return 0;
            } catch (Exception ex) {
                MessageBox.Show(
                    "Unable to launch RenderPrep AI Studio:\n" + ex.Message,
                    "RenderPrep AI Studio",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return 1;
            }
        }
    }
}
