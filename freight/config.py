"""Fixed inputs for the fictional distributor: places, vendors and the synthetic rate card.

Geography is real (public city coordinates). Companies, shipments and rates are synthetic.
"""

COMPANY = "Caprock Grocers Supply"
TAGLINE = "Fictional grocery distributor, South Central US. Synthetic shipments and rates."
YEAR = 2024
SEED = 2024
CUTOFF = "December 31, 2024"

# Receiving distribution centres: (code, city, lat, lon)
DCS = [
    ("DAL", "Dallas, TX", 32.78, -96.80), ("HOU", "Houston, TX", 29.76, -95.37),
    ("SAT", "San Antonio, TX", 29.42, -98.49), ("OKC", "Oklahoma City, OK", 35.47, -97.52),
    ("LIT", "Little Rock, AR", 34.75, -92.29), ("SHV", "Shreveport, LA", 32.53, -93.75),
    ("ABQ", "Albuquerque, NM", 35.08, -106.65), ("MEM", "Memphis, TN", 35.15, -90.05),
]

# Vendor ship-from cities: (city, lat, lon)
ORIGINS = [
    ("Chicago, IL", 41.88, -87.63), ("Minneapolis, MN", 44.98, -93.27), ("Kansas City, MO", 39.10, -94.58),
    ("Omaha, NE", 41.26, -95.94), ("Denver, CO", 39.74, -104.99), ("Atlanta, GA", 33.75, -84.39),
    ("Nashville, TN", 36.16, -86.78), ("Fresno, CA", 36.74, -119.79), ("Salinas, CA", 36.68, -121.66),
    ("Boise, ID", 43.62, -116.20), ("Green Bay, WI", 44.51, -88.02), ("Battle Creek, MI", 42.32, -85.18),
    ("Columbus, OH", 39.96, -83.00), ("Harrisburg, PA", 40.27, -76.88), ("Charlotte, NC", 35.23, -80.84),
    ("Jacksonville, FL", 30.33, -81.66), ("Tampa, FL", 27.95, -82.46), ("New Orleans, LA", 29.95, -90.07),
    ("St. Louis, MO", 38.63, -90.20), ("Indianapolis, IN", 39.77, -86.16), ("Louisville, KY", 38.25, -85.76),
    ("Des Moines, IA", 41.59, -93.62), ("Wichita, KS", 37.69, -97.34), ("Lubbock, TX", 33.58, -101.86),
    ("El Paso, TX", 31.76, -106.49), ("Phoenix, AZ", 33.45, -112.07), ("Salt Lake City, UT", 40.76, -111.89),
    ("Sacramento, CA", 38.58, -121.49), ("Portland, OR", 45.52, -122.68), ("Yakima, WA", 46.60, -120.51),
    ("Fargo, ND", 46.88, -96.79), ("Sioux Falls, SD", 43.55, -96.73), ("Milwaukee, WI", 43.04, -87.91),
    ("Cincinnati, OH", 39.10, -84.51), ("Birmingham, AL", 33.52, -86.80), ("Jackson, MS", 32.30, -90.18),
    ("Mobile, AL", 30.69, -88.04), ("McAllen, TX", 26.20, -98.23), ("Amarillo, TX", 35.22, -101.83),
    ("Tulsa, OK", 36.15, -95.99),
]
_FIRST = ["Redbud", "Harvest Row", "Silver Prairie", "Copper Kettle", "Juniper Ridge", "Blue Mesa", "Oak Hollow",
          "Sunfield", "Lakeshore", "High Plains", "Cedar Gate", "Willow Creek", "Iron Range", "Sandhill", "Coral Bay",
          "Maple Run", "Granite Peak", "Bramble", "Stonebridge", "Meadowlark"]
_SECOND = ["Foods", "Provisions", "Dairy", "Produce", "Bakery", "Snacks", "Beverages", "Canning", "Mills", "Packing"]
VENDORS = [(f"V{101 + i}", f"{_FIRST[i % 20]} {_SECOND[(i * 7) % 10]}", *ORIGINS[i]) for i in range(len(ORIGINS))]

# Synthetic rate card (no public benchmark is used; every rate below is invented for the case)
ROAD_FACTOR = 1.18          # road miles per great-circle mile
FTL_BASE_PER_MILE = 2.20    # contract linehaul, all-in including fuel
FTL_SHORT_HAUL = 260.0      # fixed component spread over the miles: short hauls cost more per mile
FTL_MIN = 950.0             # minimum FTL charge
LTL_CWT_BASE = 9.0          # LTL $ per hundredweight, fixed part
LTL_CWT_PER_MILE = 0.016    # LTL $ per hundredweight per mile
LTL_MIN = 185.0             # minimum LTL charge
TRUCK_LBS = 44_000          # FTL weight capacity
PALLET_LBS = 1_400          # average pallet weight

# Review thresholds
CONSOLIDATION_MIN_WEEKS = 26      # weeks a lane's LTL would have filled a truck more cheaply
CONSOLIDATION_MIN_SAVING = 10_000 # modeled annual saving to list a lane as a candidate
CREEP_THRESHOLD = 0.08            # H2 billed vs contract rate above this ratio flags rate creep
ACCESSORIAL_FLOOR = 400.0         # an accessorial above this, and 4x the mode median, is an outlier
