idf_component_register(
    SRCS "main.c" "adf4158.c" "ad7380_capture.c" "rf_power.c" "chirp_dsp.c" "sensors.c" "oled.c" "link.c"
    INCLUDE_DIRS "."
    REQUIRES esp_driver_gpio esp_driver_i2s esp_driver_i2c esp_driver_usb_serial_jtag esp_adc esp_timer esp_driver_ledc nvs_flash
)
