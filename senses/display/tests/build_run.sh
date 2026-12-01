sudo dtparam spi=on 2>/dev/null || true
docker build -q -t gc9a01a-demo .
echo "Running demo, cancel with Ctrl+C"
docker run --rm -it \
  --device /dev/spidev0.0 \
  --device /dev/gpiochip0 \
  gc9a01a-demo