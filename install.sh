#!/data/data/com.termux/files/usr/bin/bash
# Ultron installer (Termux)
set -e

pkg update -y
pkg install -y python android-tools termux-api git

# contacts.txt private hai (GitHub par nahi jaati), isliye example se bana do
cd "$(dirname "$0")"
if [ ! -f contacts.txt ]; then
  cp contacts.txt.example contacts.txt
  echo "contacts.txt bana diya. Apne naam/number usme daalo: nano contacts.txt"
fi

# shortcut: sirf `ultron` likhne se chale
if ! grep -q "alias ultron=" ~/.bashrc 2>/dev/null; then
  echo "alias ultron='python $(pwd)/ultron.py'" >> ~/.bashrc
  echo "alias ultronv='python $(pwd)/ultron.py voice'" >> ~/.bashrc
fi

echo
echo "Done. Ab ye karo:"
echo "1) Phone Settings > Developer options > Wireless debugging ON"
echo "2) python ultron.py pair IP:PORT CODE      (pairing code wale screen se)"
echo "3) python ultron.py connect IP:PORT        (main Wireless debugging screen ka IP:PORT)"
echo "4) python ultron.py setkey                 (chat/Jarvis mode ke liye API key)"
echo "5) python ultron.py   ya   python ultron.py voice"
