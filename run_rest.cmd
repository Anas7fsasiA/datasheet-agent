@echo off
python agent_main.py data/pdf/pic16f877a.pdf PIC16F877A
python agent_main.py data/pdf/msp430g2553.pdf MSP430G2553
python main.py data/pdf/atmega2560.pdf ATmega2560 60
python main.py data/pdf/nrf52840.pdf nRF52840 60
python main.py data/pdf/rp2040.pdf RP2040 60
python main.py data/pdf/pic16f877a.pdf PIC16F877A
python main.py data/pdf/msp430g2553.pdf MSP430G2553
python baseline_main.py data/pdf/atmega2560.pdf
python baseline_main.py data/pdf/nrf52840.pdf
python baseline_main.py data/pdf/pic16f877a.pdf
python baseline_main.py data/pdf/rp2040.pdf
python baseline_main.py data/pdf/msp430g2553.pdf
echo DONE