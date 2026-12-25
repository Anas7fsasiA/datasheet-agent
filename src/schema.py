from typing import Optional
from pydantic import BaseModel, Field


class ParamValue(BaseModel):
    found: bool = Field(description="Чи знайдено параметр у тексті")
    value: Optional[float] = None
    unit: Optional[str] = None
    page: Optional[int] = None
    evidence: Optional[str] = Field(
        default=None, description="Дослівна цитата з документа"
    )


class DatasheetData(BaseModel):
    device_name: Optional[str] = None
    supply_voltage_min: ParamValue
    supply_voltage_max: ParamValue
    max_clock_frequency: ParamValue
    flash_memory: ParamValue
    sram: ParamValue
    eeprom: ParamValue
    operating_temp_min: ParamValue
    operating_temp_max: ParamValue
    gpio_count: ParamValue
    adc_resolution: ParamValue