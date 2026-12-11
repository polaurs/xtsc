#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$root/../.." && pwd)"
version="$(node -p "require('$root/package.json').version")"
name="static-ts-vscode-$version"
build="$(mktemp -d "${TMPDIR:-/tmp}/xtsc-vsix.XXXXXX")"
trap 'rm -rf "$build"' EXIT

mkdir -p "$build/extension/syntaxes" "$build/extension/snippets"
cp "$root/package.json" "$build/extension/"
cp "$root/extension.js" "$build/extension/"
cp "$root/diagnostics.js" "$build/extension/"
cp "$root/completions.js" "$build/extension/"
cp "$root/definitions.js" "$build/extension/"
cp "$root/check-client.js" "$build/extension/"
cp "$root/language-configuration.json" "$build/extension/"
cp "$root/README.md" "$build/extension/"
cp "$root/syntaxes/static-ts.tmLanguage.json" "$build/extension/syntaxes/"
cp "$root/snippets/static-ts.code-snippets" "$build/extension/snippets/"

cat > "$build/[Content_Types].xml" <<'EOF'
<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension=".vsixmanifest" ContentType="text/xml" />
  <Default Extension=".json" ContentType="application/json" />
  <Default Extension=".md" ContentType="text/markdown" />
  <Default Extension=".js" ContentType="application/javascript" />
  <Default Extension=".code-snippets" ContentType="application/json" />
</Types>
EOF

cat > "$build/extension.vsixmanifest" <<EOF
<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">
  <Metadata>
    <Identity Language="en-US" Id="static-ts-vscode" Version="$version" Publisher="static-ts" />
    <DisplayName>XTS</DisplayName>
    <Description xml:space="preserve">XTS language support for .xts files</Description>
    <Tags>typescript,native,xts,static-ts</Tags>
    <Categories>Programming Languages</Categories>
    <GalleryFlags>Public</GalleryFlags>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="^1.85.0" />
    </Properties>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code" />
  </Installation>
  <Dependencies />
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true" />
    <Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md" Addressable="true" />
  </Assets>
</PackageManifest>
EOF

mkdir -p "$repo/dist"
output="$repo/dist/$name.vsix"
rm -f "$output"
(
  cd "$build"
  zip -q -r "$output" '[Content_Types].xml' extension.vsixmanifest extension
)
printf '%s\n' "$output"
