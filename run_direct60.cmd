@echo off
del /q data\parsed\*.json
python main.py data/pdf/atmega328p.pdf ATmega328P 60
python main.py data/pdf/attiny85.pdf ATtiny85 60
python main.py data/pdf/atmega2560.pdf ATmega2560 60
python main.py data/pdf/esp32.pdf ESP32-D0WD 60
python main.py data/pdf/stm32f103rbt7.pdf STM32F103RBT7 60
python main.py data/pdf/msp430g2553.pdf MSP430G2553 60
python main.py data/pdf/nrf52840.pdf nRF52840 60
python main.py data/pdf/pic16f877a.pdf PIC16F877A 60
python main.py data/pdf/rp2040.pdf RP2040 60
echo DONE