# Firejail profile for F.R.I.D.A.Y. Assistant
# Enables sandboxed execution while allowing access to required Python/Qt/Audio components

# Allow persistent application directory and configs
noblacklist ${HOME}/.local/share/friday-assistant
noblacklist ${HOME}/.config/friday-assistant
noblacklist ${HOME}/.config/autostart

# Security and isolation settings
caps.drop all
netfilter
noroot
