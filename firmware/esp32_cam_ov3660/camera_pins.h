/**
 * @file camera_pins.h
 * @brief Pin definitions for AI-Thinker ESP32-CAM with OV3660 sensor (Tested & Verified)
 */

#ifndef CAMERA_PINS_H
#define CAMERA_PINS_H

// Verified AI-Thinker ESP32-CAM Pin Mapping
#define PWDN_GPIO_NUM     32   // Power-down pin (32 for AI-Thinker)
#define RESET_GPIO_NUM    -1   // Software reset (connected to board reset)
#define XCLK_GPIO_NUM      0   // Master clock
#define SIOD_GPIO_NUM     26   // SCCB Data
#define SIOC_GPIO_NUM     27   // SCCB Clock

#define Y9_GPIO_NUM       35
#define Y8_GPIO_NUM       34
#define Y7_GPIO_NUM       39
#define Y6_GPIO_NUM       36
#define Y5_GPIO_NUM       21
#define Y4_GPIO_NUM       19
#define Y3_GPIO_NUM       18
#define Y2_GPIO_NUM        5
#define VSYNC_GPIO_NUM    25
#define HREF_GPIO_NUM     23
#define PCLK_GPIO_NUM     22

// Board Status Indicators
#define FLASH_LED_PIN      4   // Onboard High-Power Flash LED
#define STATUS_LED_PIN    33   // Small Red Status LED (Active LOW)

#endif // CAMERA_PINS_H
