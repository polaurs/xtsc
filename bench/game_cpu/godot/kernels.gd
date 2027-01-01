extends Node

class Box:
	var value: Vector3

	func _init(v: Vector3) -> void:
		value = v


func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 5 or OS.is_debug_build() or not OS.has_feature("template"):
		get_tree().quit(2)
		return
	print("template_release ", Engine.get_version_info().string)
	if args[0] == "csharp":
		var managed: Node = load("res://Kernels.cs").new()
		add_child(managed)
	elif args[0] == "gdscript":
		get_tree().quit(measure(args[1], int(args[2]), int(args[3]), args[4]))
	else:
		get_tree().quit(2)


func load_vectors(path: String, n: int) -> PackedVector3Array:
	var floats := FileAccess.get_file_as_bytes(path).to_float32_array()
	var result := PackedVector3Array()
	if floats.size() == n * 3:
		result.resize(n)
		for i: int in n:
			result[i] = Vector3(floats[3 * i], floats[3 * i + 1], floats[3 * i + 2])
	return result


func measure(kind: String, n: int, samples: int, root: String) -> int:
	if n <= 0 or n > 1000000 or samples <= 0 or (kind == "allocate" and n % 1000 != 0):
		return 2
	var a := load_vectors(root.path_join("a.bin"), n)
	var b := load_vectors(root.path_join("b.bin"), n)
	var expected := FileAccess.get_file_as_bytes(root.path_join("r.bin"))
	var out := PackedVector3Array()
	var flags := PackedByteArray()
	var slots: Array[Box] = []
	if kind == "collide":
		flags.resize(n)
	else:
		out.resize(n)
	if kind == "allocate":
		slots.resize(1000)
	if a.size() != n or b.size() != n or expected.size() != out.size() * 12 + flags.size():
		return 3
	var affine := Transform3D(Vector3(1, -0.25, 0.5), Vector3(0.5, 1, -0.25),
			Vector3(-0.25, 0.5, 1), Vector3(2, -1, 0.25))
	for pass_index: int in samples:
		out.fill(Vector3(NAN, NAN, NAN))
		flags.fill(255)
		var start := Time.get_ticks_usec()
		match kind:
			"cross":
				for i: int in n:
					out[i] = a[i].cross(b[i])
			"transform":
				for i: int in n:
					out[i] = affine * a[i]
			"move":
				for i: int in n:
					out[i] = a[i] + b[i] * 0.015625
			"collide":
				for i: int in n:
					var d := a[i] - b[i]
					flags[i] = int(d.dot(d) <= 1.0)
			"allocate":
				for base: int in range(0, n, 1000):
					for j: int in 1000:
						slots[j] = Box.new(a[base + j])
					for j: int in 1000:
						out[base + j] = slots[j].value
						slots[j] = null
			_:
				return 2
		var elapsed := Time.get_ticks_usec() - start
		if (flags if kind == "collide" else out.to_byte_array()) != expected:
			return 5
		print(elapsed * 1000)
	return 0
