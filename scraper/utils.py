# scraper/utils.py
import re
from typing import Tuple
from urllib.parse import urlparse, unquote

def create_slug(name: str, location: str = "") -> str:
    text = f"{name} {location}".strip().lower()
    text = re.sub(r'[^\w\s-]', '', text)
    text = re.sub(r'\s+', '-', text)
    return re.sub(r'-+', '-', text).strip('-')

def parse_justdial_city_from_url(url: str) -> str:
    try:
        path = urlparse(url).path
        parts = [p for p in path.split('/') if p]
        if parts:
            city = unquote(parts[0]).replace('-', ' ')
            return city.title()
    except:
        pass
    return "Unknown City"

def parse_location_and_sublocation_from_url(url: str) -> Tuple[str, str]:
    """
    Parse location (city) and sublocation from JustDial URL.
    URL format examples:
    - https://www.justdial.com/Gurgaon/CA-in-Gurgaon-Sector-7/nct-10066128
    - https://www.justdial.com/Visakhapatnam/CA-in-Visakhapatnam
    Returns: (location, sublocation)
    """
    try:
        path = urlparse(url).path
        parts = [p for p in path.split('/') if p]
        
        location = "Unknown"
        sublocation = "all"  # Default to "all" if not found
        
        if len(parts) >= 1:
            # First part is the city/location
            location = unquote(parts[0]).replace('-', ' ').title()
        
        if len(parts) >= 2:
            # Second part is the category, which may contain sublocation
            # Example: "CA-in-Gurgaon-Sector-7" -> extract "Sector-7"
            # Keep original with hyphens for better pattern matching
            category_with_hyphens = unquote(parts[1])
            category = category_with_hyphens.replace('-', ' ')
            
            city_lower = location.lower()
            
            # Pattern 1: "CA-in-{city}-{sublocation}" -> extract after city
            # Match: "CA-in-Gurgaon-Sector-7" -> "Sector-7"
            pattern1 = rf'\b{re.escape(city_lower)}\s*-\s*(.+?)(?:\s*-\s*nct|$)'
            match1 = re.search(pattern1, category_with_hyphens, re.IGNORECASE)
            if match1:
                sublocation = match1.group(1).replace('-', ' ').strip()
                sublocation = re.sub(r'\s+', ' ', sublocation).title()
            else:
                # Pattern 2: "CA in {city} {sublocation}" -> extract after city
                pattern2 = rf'\bin\s+{re.escape(city_lower)}\s+(.+?)(?:\s*-\s*nct|$)'
                match2 = re.search(pattern2, category, re.IGNORECASE)
                if match2:
                    sublocation = match2.group(1).strip()
                    sublocation = re.sub(r'\s+', ' ', sublocation).title()
                else:
                    # Pattern 3: Look for common sublocation patterns (Sector, Area, Phase, etc.)
                    sublocation_patterns = [
                        r'(Sector\s*\d+)',
                        r'(Area\s*\d+)',
                        r'(Phase\s*\d+)',
                        r'(Sector\s*[A-Z]?\d+)',  # Sector-7, Sector-18, Sector-A
                        r'([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)',  # Capitalized words (e.g., "Andheri East", "Navi Mumbai")
                    ]
                    
                    for pattern in sublocation_patterns:
                        matches = re.findall(pattern, category_with_hyphens.replace('-', ' '), re.IGNORECASE)
                        if matches:
                            # Take the last match (usually the actual sublocation)
                            potential = matches[-1]
                            # Skip if it's too generic or matches the city
                            if potential.lower() not in [city_lower, 'ca', 'in', 'nct']:
                                sublocation = potential.strip().replace('-', ' ').title()
                                break
        
        # Clean up sublocation - remove any trailing city references
        if sublocation and sublocation != "all":
            sublocation = re.sub(rf'\s*,\s*{re.escape(location)}.*$', '', sublocation, flags=re.IGNORECASE)
            sublocation = sublocation.strip()
            # If it looks like an ID (starts with nct-, has numbers), skip it
            if re.match(r'^nct-?\d+', sublocation, re.IGNORECASE):
                sublocation = "all"
        
        return (location, sublocation if sublocation else "all")
    except Exception as e:
        pass
    return ("Unknown", "all")