#!/usr/bin/env bash
# Install the `code-explainer` command, icon and desktop menu entry for this user,
# and Code Explainer's own Claude container launcher (claude-code-explainer-docker).
set -euo pipefail
HERE="$(dirname "$(readlink -f "$0")")"
mkdir -p ~/.local/bin ~/.local/share/applications
chmod +x "$HERE/run.sh"
ln -sf "$HERE/run.sh" ~/.local/bin/code-explainer
for s in 16 24 32 48 64 128 256 512; do
  d=~/.local/share/icons/hicolor/${s}x${s}/apps; mkdir -p "$d"
  cp "$HERE/icons/code-explainer-$s.png" "$d/code-explainer.png"
done
cat > ~/.local/share/applications/code-explainer.desktop <<DESK
[Desktop Entry]
Type=Application
Version=1.0
Name=Code Explainer
GenericName=Code Reader
Comment=Read an application's code with Claude's explanation beside it (Python, JavaScript, C++, Java and more)
Keywords=code;explain;source;python;javascript;java;c++;claude;
Exec=$HOME/.local/bin/code-explainer %f
Icon=code-explainer
Terminal=false
Categories=Development;Utility;
StartupNotify=true
StartupWMClass=code-explainer
DESK
gtk-update-icon-cache -q ~/.local/share/icons/hicolor 2>/dev/null || true
update-desktop-database -q ~/.local/share/applications 2>/dev/null || true
bash "$HERE/claude-code-explainer-docker/install.sh" || echo "(Explanations not set up: see above)"
echo "Installed: run 'code-explainer'"
