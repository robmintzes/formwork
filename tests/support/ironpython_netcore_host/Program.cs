using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Runtime.Loader;
using IronPython.Hosting;
using Microsoft.Scripting.Hosting;

namespace FormworkIronPythonHost
{
    internal static class Program
    {
        private const string StdlibResource = "pyRevitLoader.python_2712pr_lib.zip";

        private static int Main(string[] args)
        {
            if (args.Length != 3)
            {
                Console.Error.WriteLine(
                    "usage: FormworkIronPythonHost <engineDir> <stdlibZip> <script.py>");
                return 2;
            }
            string engineDir = args[0];
            if (!File.Exists(Path.Combine(engineDir, "pyRevitLabs.IronPython.dll")))
            {
                Console.Error.WriteLine("engine assemblies not found in " + engineDir);
                return 2;
            }

            // The engine assemblies are not in this app's deps.json, so the default load
            // context asks here; answer only with files from the pyRevit engine folder.
            AssemblyLoadContext.Default.Resolving += (context, name) =>
            {
                string candidate = Path.Combine(engineDir, name.Name + ".dll");
                return File.Exists(candidate) ? context.LoadFromAssemblyPath(candidate) : null;
            };

            // Wait for the parent to put this process in its Windows job.
            if (Console.ReadLine() != "start")
            {
                return 2;
            }
            return Run(engineDir, args[1], args[2]);
        }

        // Kept out of Main so no IronPython type is bound before the resolver is in place.
        [MethodImpl(MethodImplOptions.NoInlining)]
        private static int Run(string engineDir, string stdlibZip, string script)
        {
            try
            {
                EnsureStdlib(engineDir, stdlibZip);
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine("stdlib extraction failed: " + ex);
                return 2;
            }

            ScriptEngine engine = Python.CreateEngine();
            int exitCode = 0;
            try
            {
                var paths = new List<string> { stdlibZip };
                engine.SetSearchPaths(paths);
                ScriptScope scope = engine.CreateScope();
                engine.CreateScriptSourceFromFile(script).Execute(scope);
            }
            catch (Exception ex)
            {
                exitCode = 1;
                string formatted;
                try
                {
                    formatted = engine.GetService<ExceptionOperations>().FormatException(ex);
                }
                catch (Exception)
                {
                    formatted = ex.ToString();
                }
                Console.Error.WriteLine(formatted);
            }
            finally
            {
                try
                {
                    engine.Runtime.Shutdown();
                }
                catch (Exception ex)
                {
                    Console.Error.WriteLine("engine shutdown failed: " + ex.Message);
                }
                Console.Out.Flush();
                Console.Error.Flush();
            }
            return exitCode;
        }

        // pyRevitLoader.dll embeds the IronPython stdlib as a zip resource; pyRevit extracts
        // it at startup and puts the zip on the engine's search path. Same here.
        private static void EnsureStdlib(string engineDir, string stdlibZip)
        {
            Assembly loader = AssemblyLoadContext.Default.LoadFromAssemblyPath(
                Path.Combine(engineDir, "pyRevitLoader.dll"));
            using (Stream stream = loader.GetManifestResourceStream(StdlibResource))
            {
                if (stream == null)
                {
                    throw new InvalidOperationException(
                        "embedded IronPython stdlib resource not found: " + StdlibResource);
                }
                using (FileStream file = File.Create(stdlibZip))
                {
                    stream.CopyTo(file);
                }
            }
        }
    }
}
