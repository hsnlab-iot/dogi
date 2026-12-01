sudo dtparam spi=on
docker build -t dogzilla-eye-display .
docker run --rm -it -p 8090:8090 \
    --device /dev/spidev0.0 \
    --device /dev/gpiochip0 \
    dogzilla-eye-display