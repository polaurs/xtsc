using Godot;
using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;

public partial class Kernels : Node
{
    private sealed class Box(Vector3 value)
    {
        public readonly Vector3 Value = value;
    }

    public override void _Ready()
    {
        var args = OS.GetCmdlineUserArgs();
        GD.Print("dotnet ", System.Environment.Version);
        GetTree().Quit(Measure(args[1], int.Parse(args[2]), int.Parse(args[3]), args[4]));
    }

    private static int Measure(string kind, int n, int samples, string root)
    {
        if (n <= 0 || n > 1000000 || samples <= 0 || (kind == "allocate" && n % 1000 != 0))
            return 2;
        Vector3[] Read(string path)
        {
            using var stream = File.OpenRead(Path.Combine(root, path));
            if (stream.Length != 12 * n) return [];
            var values = new Vector3[n];
            stream.ReadExactly(MemoryMarshal.AsBytes(values.AsSpan()));
            return values;
        }
        var a = Read("a.bin");
        var b = Read("b.bin");
        var expected = File.ReadAllBytes(Path.Combine(root, "r.bin"));
        var output = new Vector3[kind == "collide" ? 0 : n];
        var flags = new byte[kind == "collide" ? n : 0];
        var slots = new Box[kind == "allocate" ? 1000 : 0];
        Span<byte> result = kind == "collide" ? flags : MemoryMarshal.AsBytes(output.AsSpan());
        if (a.Length != n || b.Length != n || expected.Length != result.Length)
            return 3;
        var affine = new Transform3D(new Vector3(1, -0.25f, 0.5f), new Vector3(0.5f, 1, -0.25f),
            new Vector3(-0.25f, 0.5f, 1), new Vector3(2, -1, 0.25f));
        for (int pass = 0; pass < samples; ++pass)
        {
            result.Fill(255);
            long start = Stopwatch.GetTimestamp();
            switch (kind)
            {
                case "cross":
                    for (int i = 0; i < n; ++i)
                        output[i] = a[i].Cross(b[i]);
                    break;
                case "transform":
                    for (int i = 0; i < n; ++i)
                        output[i] = affine * a[i];
                    break;
                case "move":
                    for (int i = 0; i < n; ++i)
                        output[i] = a[i] + b[i] * 0.015625f;
                    break;
                case "collide":
                    for (int i = 0; i < n; ++i)
                    {
                        var d = a[i] - b[i];
                        flags[i] = (byte)(d.Dot(d) <= 1.0f ? 1 : 0);
                    }
                    break;
                case "allocate":
                    for (int index = 0; index < n; index += 1000)
                    {
                        for (int j = 0; j < 1000; ++j)
                            slots[j] = new Box(a[index + j]);
                        for (int j = 0; j < 1000; ++j)
                        {
                            output[index + j] = slots[j].Value;
                            slots[j] = null;
                        }
                    }
                    break;
                default:
                    return 2;
            }
            long elapsed = Stopwatch.GetElapsedTime(start).Ticks;
            if (!result.SequenceEqual(expected))
                return 5;
            GD.Print(elapsed * 100);
        }
        return 0;
    }
}
