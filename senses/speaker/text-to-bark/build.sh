sudo pinctrl 16 op dh
# if dtoverlay already has max98357a, then don't apply
sudo dtoverlay max98357a

docker build -t dog-speaker .

# if not running already
docker run --rm -d \
  --device /dev/snd \
  --group-add audio \
  -p 8081:8081 \
  -e ALSA_DEVICE=plughw:CARD=MAX98357A,DEV=0 \
  dog-speaker python3 voice_server.py

# test - use this for output
docker run --rm \
  --network host \
  --device /dev/snd \
  --group-add audio \
  -e VOICE_SERVER_URL=http://127.0.0.1:8081 \
  -e ALSA_DEVICE=plughw:CARD=MAX98357A,DEV=0 \
  dog-speaker \
  python3 voice_client.py "Hello, I am the robot dog"