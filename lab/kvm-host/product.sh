# In the emulated host, as the user lab: the product's own two installers, unchanged, from the archive that .github/archive.py makes of the checkout. The web UI is left out: no probe needs it.
set -ex
mkdir -p ~/cs && tar xzf ~/a.tar.gz --strip-components=1 -C ~/cs
cd ~/cs
sudo ./install-host.sh --user lab
./install.sh --yes --no-launchers --skip web
echo PRODUCT-DONE
