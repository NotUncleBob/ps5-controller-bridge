"""Stands in for protoc where there is none (Windows): builds the FileDescriptorSet (takion.pb) that nanopb_generator.py
reads, from chiaki-ng's lib/protobuf/takion.proto, and the nanopb_pb2.py module the generator itself needs, from
nanopb's generator/proto/nanopb.proto. Covers what those two files use: proto2, a package or none, imports, file
options (ignored), nested messages and enums, required/optional/repeated fields, [default = X] and `extend` blocks.
Anything else stops with an error instead of guessing.

Usage: python proto2pb.py takion.proto takion.pb
       python proto2pb.py --pb2 nanopb.proto nanopb_pb2.py
"""
import re
import sys

from google.protobuf import descriptor_pb2 as d

SCALARS = {
    "double": d.FieldDescriptorProto.TYPE_DOUBLE, "float": d.FieldDescriptorProto.TYPE_FLOAT,
    "int64": d.FieldDescriptorProto.TYPE_INT64, "uint64": d.FieldDescriptorProto.TYPE_UINT64,
    "int32": d.FieldDescriptorProto.TYPE_INT32, "fixed64": d.FieldDescriptorProto.TYPE_FIXED64,
    "fixed32": d.FieldDescriptorProto.TYPE_FIXED32, "bool": d.FieldDescriptorProto.TYPE_BOOL,
    "string": d.FieldDescriptorProto.TYPE_STRING, "bytes": d.FieldDescriptorProto.TYPE_BYTES,
    "uint32": d.FieldDescriptorProto.TYPE_UINT32, "sfixed32": d.FieldDescriptorProto.TYPE_SFIXED32,
    "sfixed64": d.FieldDescriptorProto.TYPE_SFIXED64, "sint32": d.FieldDescriptorProto.TYPE_SINT32,
    "sint64": d.FieldDescriptorProto.TYPE_SINT64,
}
LABELS = {"required": d.FieldDescriptorProto.LABEL_REQUIRED, "optional": d.FieldDescriptorProto.LABEL_OPTIONAL,
          "repeated": d.FieldDescriptorProto.LABEL_REPEATED}


def tokens(text):
    text = re.sub(r"//[^\n]*", "", text)
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.findall(r'"[^"]*"|[A-Za-z_][A-Za-z0-9_.]*|-?\d+(?:\.\d+)?|[{}=;\[\]]', text)


class Parser:
    def __init__(self, toks):
        self.t = toks
        self.i = 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self, want=None):
        tok = self.peek()
        if tok is None or (want is not None and tok != want):
            sys.exit(f"proto2pb: expected {want!r}, got {tok!r} at token {self.i}")
        self.i += 1
        return tok

    def enum(self, e):
        e.name = self.take()
        self.take("{")
        while self.peek() != "}":
            v = e.value.add()
            v.name = self.take()
            self.take("=")
            v.number = int(self.take())
            self.take(";")
        self.take("}")

    def field(self, f, owner):
        f.label = LABELS[self.take()]
        typ = self.take()
        f.name = self.take()
        self.take("=")
        f.number = int(self.take())
        if self.peek() == "[":
            self.take("[")
            if self.take() != "default":
                sys.exit(f"proto2pb: only [default = X] is supported ({owner}.{f.name})")
            self.take("=")
            f.default_value = self.take().strip('"')
            self.take("]")
        self.take(";")
        return typ

    def message(self, m, fields):
        m.name = self.take()
        self.take("{")
        while self.peek() != "}":
            tok = self.peek()
            if tok == "message":
                self.take()
                self.message(m.nested_type.add(), fields)
            elif tok == "enum":
                self.take()
                self.enum(m.enum_type.add())
            elif tok in LABELS:
                f = m.field.add()
                fields.append((m, f, self.field(f, m.name)))
            else:
                sys.exit(f"proto2pb: unsupported {tok!r} in message {m.name}")
        self.take("}")


def parse(src, name):
    p = Parser(tokens(open(src, encoding="utf-8").read()))
    fd = d.FileDescriptorProto(name=name, syntax="proto2")
    fields = []
    while p.peek() is not None:
        tok = p.take()
        if tok == "syntax":
            p.take("=")
            if p.take().strip('"') != "proto2":
                sys.exit("proto2pb: only proto2")
            p.take(";")
        elif tok == "package":
            fd.package = p.take()
            p.take(";")
        elif tok == "import":
            fd.dependency.append(p.take().strip('"'))
            p.take(";")
        elif tok == "option":  # file options (java_package and the like): not needed by nanopb
            while p.take() != ";":
                pass
        elif tok == "message":
            p.message(fd.message_type.add(), fields)
        elif tok == "enum":
            p.enum(fd.enum_type.add())
        elif tok == "extend":
            extendee = p.take()
            p.take("{")
            while p.peek() != "}":
                f = fd.extension.add()
                f.extendee = "." + extendee
                fields.append((None, f, p.field(f, extendee)))
            p.take("}")
        else:
            sys.exit(f"proto2pb: unsupported top-level {tok!r}")
    return fd, fields


def main(src, out, as_pb2=False):
    fd, fields = parse(src, "nanopb.proto" if as_pb2 else "takion.proto")

    # Every message and enum by full name, then each field's type looked up from its scope outwards, as protoc does.
    kinds = {}

    def walk(prefix, msgs, enums):
        for e in enums:
            kinds[f"{prefix}.{e.name}"] = "enum"
        for m in msgs:
            kinds[f"{prefix}.{m.name}"] = "message"
            walk(f"{prefix}.{m.name}", m.nested_type, m.enum_type)

    root = f".{fd.package}" if fd.package else ""
    walk(root, fd.message_type, fd.enum_type)
    if "google/protobuf/descriptor.proto" in fd.dependency:  # nanopb.proto names its types
        dp = d.FileDescriptorProto()
        d.DESCRIPTOR.CopyToProto(dp)
        walk(".google.protobuf", dp.message_type, dp.enum_type)
    scope_of = {}

    def scopes(prefix, msgs):
        for m in msgs:
            scope_of[id(m)] = f"{prefix}.{m.name}"
            scopes(f"{prefix}.{m.name}", m.nested_type)

    scopes(root, fd.message_type)
    for m, f, typ in fields:
        if typ in SCALARS:
            f.type = SCALARS[typ]
            continue
        # From the field's scope outwards, as protoc resolves names.
        scope = scope_of[id(m)] if m is not None else root
        found = None
        while True:
            cand = f"{scope}.{typ}"
            if cand in kinds:
                found = cand
                break
            if not scope:
                break
            scope = scope.rsplit(".", 1)[0]
        if not found:
            sys.exit(f"proto2pb: unknown type {typ} for field {f.name}")
        f.type_name = found
        f.type = d.FieldDescriptorProto.TYPE_ENUM if kinds[found] == "enum" else d.FieldDescriptorProto.TYPE_MESSAGE
        if f.type == d.FieldDescriptorProto.TYPE_MESSAGE and f.HasField("default_value"):
            sys.exit(f"proto2pb: a default on a message field ({f.name})")

    # The same checks protoc would make when it loads the file.
    from google.protobuf import descriptor_pool
    pool = descriptor_pool.DescriptorPool()
    if "google/protobuf/descriptor.proto" in fd.dependency:
        d.DESCRIPTOR.CopyToProto(dep := d.FileDescriptorProto())
        pool.Add(dep)
    pool.Add(fd)
    if as_pb2:
        # The module protoc --python_out writes, in its current form.
        blob = fd.SerializeToString()
        open(out, "w", encoding="utf-8").write(
            "# Generated by rp/win/proto2pb.py from nanopb.proto (no protoc on this machine).\n"
            "from google.protobuf import descriptor_pool as _descriptor_pool\n"
            "from google.protobuf import symbol_database as _symbol_database\n"
            "from google.protobuf.internal import builder as _builder\n"
            "from google.protobuf import descriptor_pb2 as google_dot_protobuf_dot_descriptor__pb2\n"
            "_sym_db = _symbol_database.Default()\n"
            f"DESCRIPTOR = _descriptor_pool.Default().AddSerializedFile({blob!r})\n"
            "_globals = globals()\n"
            "_builder.BuildMessageAndEnumDescriptors(DESCRIPTOR, _globals)\n"
            "_builder.BuildTopDescriptorsAndMessages(DESCRIPTOR, 'nanopb_pb2', _globals)\n")
    else:
        fds = d.FileDescriptorSet()
        fds.file.append(fd)
        open(out, "wb").write(fds.SerializeToString())
    print(f"proto2pb: {len(fd.message_type)} top-level messages, {len(fields)} fields -> {out}")


if __name__ == "__main__":
    if sys.argv[1] == "--pb2":
        main(sys.argv[2], sys.argv[3], as_pb2=True)
    else:
        main(sys.argv[1], sys.argv[2])
