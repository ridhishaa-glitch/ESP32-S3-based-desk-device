# ESP32-S3-Based Desk Device

A desk device designed to make the life of students easier using a 0.91-inch OLED display, an ESP32-S3, and an RTC module.

<img src="https://github.com/user-attachments/assets/52e48073-4e95-4995-9f5c-d8ea0fa03fa6" width="600" alt="Physical Device Image" />

## Components Required
* **ESP32-S3 (N16R8)**
* **0.91-inch OLED Display**
* **DS3231 RTC Module**
* **3x Push Switches**
* **USB-C Cable**
* ...and some brain 😅

## Wiring Diagram
![Wiring Diagram](https://github.com/user-attachments/assets/9a355ba8-c89e-45e4-aa95-e4794ff7e2c1)

| Component | Pin 1 | ESP32-S3 Pin | Pin 2 | ESP32-S3 Pin |
| :--- | :--- | :--- | :--- | :--- |
| **OLED Display** | VCC | 3.3V | GND | GND |
| **OLED Display** | SCL | Pin 9 | SDA | Pin 8 |
| **RTC Module** | VCC | 3.3V | GND | GND |
| **RTC Module** | SCL | Pin 9 | SDA | Pin 8 |
| **Button 1** | Terminal 1 | GND | Terminal 2 | Pin 13 |
| **Button 2** | Terminal 1 | GND | Terminal 2 | Pin 14 |
| **Button 3** | Terminal 1 | GND | Terminal 2 | Pin 15 |

## Note
This project is entirely coded in **Python**, so **CircuitPython** must be installed on your ESP32-S3 before proceeding with making this project.

## Features
1. **Entirely works offline:** Operates in AP mode.
2. **Web Control Panel:** Hosted on the ESP to control the device. (The control panel opens automatically via a captive portal when connected to Wi-Fi.)
3. **Display Screens:**
    * **Main Screen:** Shows time, temperature (from RTC), day, and date. It also shows the current task. **Button 1** is used to change screens.
    * **Second Screen:** Lists all upcoming tasks from the TODO list. **Button 2** and **3** are used to scroll through the list.
    * **Third Screen:** Pomodoro Timer. **Button 2** increases time (+5 mins), **Button 3** decreases time (-5 mins). Long press **Button 1** to start; long press **Button 2/3** to reset.
    * **Fourth Screen:** Stopwatch. **Button 2/3** to start/pause; long press **Button 2/3** to reset.
    * **Fifth Screen:** Info Panel. Shows Wi-Fi name, password, status (On/Off), and IP address. **Button 2/3** toggles Wi-Fi on and off.
4. **Web Panel Control:** Add tasks, change Wi-Fi credentials, adjust health reminder times, and set Pomodoro/break durations.

## Web Panel Screenshots
| | |
|:---:|:---:|
| ![Panel 1](https://github.com/user-attachments/assets/e2560390-6ff2-4f4f-8654-bc3b01b2666d) | ![Panel 2](https://github.com/user-attachments/assets/faa7aa39-d0ea-4f3a-a513-320a8f032e43) |
| ![Panel 3](https://github.com/user-attachments/assets/26cf6117-f67d-4aae-8d2d-8968c66eef69) | ![Panel 4](https://github.com/user-attachments/assets/e869e49d-0a77-4bb6-8a29-d4231f2a0336) |

## How to Flash the Code
1. Open [code.circuitpython.org](https://code.circuitpython.org/) in your browser. 
2. Connect your CircuitPython-flashed ESP32-S3 to your laptop using a **USB-C cable**. Use the **OTG port** mentioned on the ESP board and not the COM port.
3. Create `code.py`, `boot.py`, and `index.html` files. Put the codes in the files as provided.
4. Click on the **Restart** button and it is good to go.
5. Open the web panel on your phone; it will automatically sync the time with your device. Using the RTC module, it will keep the time even when your ESP is powered off.

---
*Like the repository and reach out if you have any queries!*

**Author:** [piyush499](https://github.com/piyush499)
