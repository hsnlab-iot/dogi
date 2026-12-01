docker build -t dogzilla-eye-model .
docker run --rm -p 8080:8080 -e PI_DISPLAY_URL=http://192.168.1.248:8090 dogzilla-eye-model