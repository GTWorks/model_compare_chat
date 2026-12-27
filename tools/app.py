"""
DeskBuddy Tools - a tiny microservice exposing two tools:
  POST /calculator  -> evaluates a math expression
  GET  /datetime    -> returns the current date & time

Nothing AI about this file. It's a plain worker department.
The agent (a separate container) calls these over the private Docker network.
"""
import datetime
import json
import os
import random
from typing import Annotated
import httpx
from pydantic import BaseModel, model_validator, Field

import redis
from fastapi import FastAPI, Query, HTTPException

app = FastAPI(title="DeskBuddy Tools")

r = redis.Redis(host=os.getenv("REDIS_HOST","redis"), port=6379, db=0)

class Calc(BaseModel):
    expression: str

class Numbers(BaseModel):
    start: int = 0
    end: int = 100

    @model_validator(mode="after")
    def validate_numbers(self):
        if self.start > self.end:
            raise ValueError("Start value cannot be greater than end value.")
        return self

class Session(BaseModel):
    session_id: str
    upto_msg: int = Field(5, ge=1, le=100)

@app.get("/")
def health():
    return {"status": "DeskBuddy Tools is live 🧰"}


@app.post("/calculator")
def calculator(c: Calc):
    """Evaluate a math expression like '23*47' or '(100-8)/4'."""
    try:
        # Demo only — never use eval on untrusted input in production!
        # The empty __builtins__ blocks access to dangerous functions,
        # but a real system would use a proper math parser.
        result = eval(c.expression, {"__builtins__": {}})
        return {"result": result}
    except Exception as e:
        return {"error": str(e)}

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30), name="IST")
@app.get("/datetime")
def now():
    """Return the current date and time in ISO format."""
    return {"now": datetime.datetime.now(IST).isoformat()}

@app.post("/randomnumber")
def randomnumber(nums: Numbers):
    """Return a random number between 0 and 100."""
    return {"randomnumber": random.randint(nums.start, nums.end)}

@app.post("/history")
def history(s:Session):
    session_id = s.session_id
    upto_msg = s.upto_msg

    items = r.lrange(f"history:{session_id}", -upto_msg, -1)
    return [json.loads(item) for item in items]

@app.get("/weather")
def weather(city: Annotated[str, Query(min_length=1, max_length=100)],
            country: Annotated[str, Query(min_length=2, max_length=2)]):
    """Current weather for a city."""
    search = {"name": city, "count": 1}
    if country:
        search["countryCode"] = country.upper()

    geo = httpx.get("https://geocoding-api.open-meteo.com/v1/search",
                    params=search, timeout=4)

    geo.raise_for_status()
    results = geo.json().get("results")
    if not results:
        raise HTTPException(status_code=404, detail=f"City not found: {city}")
    place = results[0]

    resp = httpx.get("https://api.open-meteo.com/v1/forecast", timeout=4, params={
        "latitude": place["latitude"],
        "longitude": place["longitude"],
        "current": "temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m",
    })
    resp.raise_for_status()
    data = resp.json()
    return {"city": place["name"], "state": place.get("admin1"),
            "country": place.get("country"),
            "current": data["current"], "units": data["current_units"]}