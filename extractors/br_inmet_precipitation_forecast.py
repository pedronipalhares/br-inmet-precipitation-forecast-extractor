#!/usr/bin/env python3
"""
Brazil INMET Monthly Precipitation Forecast Extractor

This extractor produces map/image PNGs and stores them directly on disk.

Downloads monthly precipitation forecast maps from INMET (Instituto Nacional de Meteorologia).
For each forecast month, downloads three types of maps:
- Total Previsto (Total Forecast) - mm of precipitation expected
- Anomalia (Anomaly) - deviation from normal
- Probabilidade (Probability) - probability of occurrence

The extractor automatically detects the latest available forecast months and downloads
all three map types for each month.

API: https://apiclima.inmet.gov.br/progp/{year}/Mensal/{month}
Web: https://clima.inmet.gov.br/progp/8

Saves to: assets/maps/INMET/
"""

import os
import sys
import json
import base64
import logging
import requests
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Optional
import time

# Ensure we can import helper utils regardless of execution context
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

class INMETMonthlyPrecipitationForecastExtractor:
    def __init__(self):
        self.api_base_url = "https://apiclima.inmet.gov.br"
        from runtime_config import assets_dir
        self.base_dir = assets_dir() / "maps/INMET"
        
        # Two separate directories
        self.historical_dir = self.base_dir / "historical"
        self.latest_dir = self.base_dir / "latest"
        
        self.historical_dir.mkdir(parents=True, exist_ok=True)
        self.latest_dir.mkdir(parents=True, exist_ok=True)
        
        # Map types available in the API response
        # The API returns 4 images but we only need these 3 based on the web interface
        self.map_types = {
            'total': 'Total_Previsto',      # Total forecast precipitation (mm)
            'anomaly': 'Anomalia',           # Anomaly from normal
            'probability': 'Probabilidade'   # Probability of occurrence
        }
        
        # Setup session with retries
        self.session = requests.Session()
        adapter = requests.adapters.HTTPAdapter(
            pool_connections=10,
            pool_maxsize=10,
            max_retries=3
        )
        self.session.mount('http://', adapter)
        self.session.mount('https://', adapter)
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36',
            'Accept': 'application/json, text/plain, */*',
            'Origin': 'https://clima.inmet.gov.br',
            'Referer': 'https://clima.inmet.gov.br/'
        })
    
    def get_available_years(self) -> List[int]:
        """Get list of available forecast years from INMET API"""
        try:
            url = f"{self.api_base_url}/anos/progp/Mensal"
            logger.info(f"Fetching available years from: {url}")
            response = self.session.get(url, timeout=30)
            
            if response.status_code == 200:
                year_data = response.json()
                # API returns list of objects with 'sigla' field containing the year
                years = [int(item['sigla']) for item in year_data if 'sigla' in item]
                logger.info(f"Available years: {years}")
                return years
            else:
                logger.error(f"Failed to get available years: HTTP {response.status_code}")
                return []
        except Exception as e:
            logger.error(f"Error fetching available years: {e}")
            return []
    
    def get_available_months(self, year: int) -> List[int]:
        """Get list of available forecast months for a given year"""
        try:
            url = f"{self.api_base_url}/meses/progp/Mensal/{year}"
            logger.info(f"Fetching available months for {year} from: {url}")
            response = self.session.get(url, timeout=30)
            
            if response.status_code == 200:
                month_data = response.json()
                # API returns list of objects with 'sigla' field containing the month number
                months = [int(item['sigla']) for item in month_data if 'sigla' in item]
                logger.info(f"Available months for {year}: {months}")
                return months
            else:
                logger.error(f"Failed to get available months for {year}: HTTP {response.status_code}")
                return []
        except Exception as e:
            logger.error(f"Error fetching available months for {year}: {e}")
            return []
    
    def get_forecast_maps(self, year: int, month: int) -> Optional[Dict]:
        """
        Get forecast maps for a specific year and month
        Returns a dict with base64-encoded images for each map type
        """
        try:
            url = f"{self.api_base_url}/progp/{year}/Mensal/{month}"
            logger.info(f"Fetching forecast maps for {year}/{month:02d} from: {url}")
            response = self.session.get(url, timeout=30)
            
            if response.status_code == 200:
                data = response.json()
                logger.info(f"Successfully fetched forecast data for {year}/{month:02d}")
                return data
            else:
                logger.error(f"Failed to get forecast for {year}/{month:02d}: HTTP {response.status_code}")
                return None
        except Exception as e:
            logger.error(f"Error fetching forecast for {year}/{month:02d}: {e}")
            return None
    
    def save_base64_image(self, base64_data: str, filepath: Path) -> bool:
        """
        Save a base64-encoded image to file
        The API returns images in format: "data:image/png;base64,iVBORw0KG..."
        """
        try:
            # Remove the data URI prefix if present
            if ',' in base64_data:
                base64_data = base64_data.split(',', 1)[1]
            
            # Decode base64 to binary
            image_data = base64.b64decode(base64_data)
            
            # Save to file
            with open(filepath, 'wb') as f:
                f.write(image_data)
            
            # Check if file is valid
            file_size = filepath.stat().st_size
            if file_size < 1000:
                logger.warning(f"⚠️ Small file detected: {filepath.name} ({file_size} bytes)")
                return False
            
            return True
            
        except Exception as e:
            logger.error(f"❌ Error saving {filepath.name}: {e}")
            return False
    
    def download_forecast_for_month(self, year: int, month: int, is_latest: bool = False) -> Dict[str, bool]:
        """
        Download all forecast maps issued in a specific month.
        The API returns forecasts for multiple months ahead (typically 4 months).
        Each month has 3 main map types: Total Previsto, Anomalia, and Probabilidade
        
        Args:
            year: Issue year
            month: Issue month
            is_latest: If True, also saves to latest folder with generic names
        
        Returns a dict with success status for each downloaded map
        """
        all_results = {}
        
        # Get forecast data from API
        forecast_data = self.get_forecast_maps(year, month)
        if not forecast_data or not isinstance(forecast_data, list):
            logger.error(f"No forecast data available for {year}/{month:02d}")
            return {}
        
        logger.info(f"\n{'='*60}")
        logger.info(f"Processing forecast ISSUED in {year}/{month:02d}{' (LATEST)' if is_latest else ''}")
        logger.info(f"API returned {len(forecast_data)} maps")
        logger.info(f"{'='*60}")
        
        # Month names for display
        month_names = {
            1: 'Janeiro', 2: 'Fevereiro', 3: 'Março', 4: 'Abril',
            5: 'Maio', 6: 'Junho', 7: 'Julho', 8: 'Agosto',
            9: 'Setembro', 10: 'Outubro', 11: 'Novembro', 12: 'Dezembro'
        }
        
        # The API returns data in groups of 4 images per forecast month
        # IMPORTANT: First forecast is for the requested month itself, then next 3 months
        forecast_count = 0
        
        for i in range(0, len(forecast_data), 4):
            if i + 2 >= len(forecast_data):
                break
            
            # Calculate which month this forecast is VALID FOR
            month_ahead = month + forecast_count
            target_month = ((month_ahead - 1) % 12) + 1
            target_year = year + (month_ahead - 1) // 12
            forecast_count += 1
            
            month_name = month_names.get(target_month, str(target_month))
            
            # Extract the three main map types for this forecast month
            maps_to_save = [
                (i, 'total', 'Total Previsto'),
                (i + 1, 'anomaly', 'Anomalia'),
                (i + 2, 'probability', 'Probabilidade')
            ]
            
            for idx, map_key, expected_label in maps_to_save:
                if idx >= len(forecast_data):
                    continue
                    
                item = forecast_data[idx]
                if not isinstance(item, dict) or 'base64' not in item:
                    continue
                
                image_data = item['base64']
                
                # Save to historical folder with full timestamp
                historical_filename = f"brazil_inmet_issued_{year}{month:02d}_valid_{target_year}{target_month:02d}_{map_key}.png"
                historical_path = self.historical_dir / historical_filename
                success = self.save_base64_image(image_data, historical_path)
                all_results[historical_filename] = success
                
                # If this is the latest issue, also save to latest folder with generic names
                if is_latest:
                    # Generic name format: brazil_precipitation_forecast_month{N}_{type}.png
                    # where N is 0 (current month), 1 (next month), 2, 3
                    latest_filename = f"brazil_precipitation_forecast_month{forecast_count-1}_{map_key}.png"
                    latest_path = self.latest_dir / latest_filename
                    self.save_base64_image(image_data, latest_path)
                    logger.info(f"  → {month_name}/{target_year} saved as month{forecast_count-1}_{map_key}")
        
        return all_results
    
    def run(self):
        """
        Main execution method - OPTIMIZED FOR SPEED
        Only processes the last 2 years, with latest month saved to both folders
        """
        logger.info("="*80)
        logger.info("Starting Brazil INMET Monthly Precipitation Forecast extraction")
        logger.info("="*80)
        logger.info(f"Historical directory: {self.historical_dir}")
        logger.info(f"Latest directory: {self.latest_dir}")
        logger.info(f"API endpoint: {self.api_base_url}/progp/{{year}}/Mensal/{{month}}")
        
        success_count = 0
        total_count = 0
        
        # Get available years
        available_years = self.get_available_years()
        if not available_years:
            logger.error("No forecast years available. Exiting.")
            return
        
        # Only process the last 2 years
        available_years = sorted(available_years, reverse=True)[:2]
        logger.info(f"Processing last 2 years: {available_years}")
        
        # Find the absolute latest issue month across all years
        latest_year = None
        latest_month = None
        
        for year in available_years:
            available_months = self.get_available_months(year)
            if available_months:
                max_month = max(available_months)
                if latest_year is None or year > latest_year or (year == latest_year and max_month > latest_month):
                    latest_year = year
                    latest_month = max_month
        
        logger.info(f"Latest forecast issue: {latest_year}/{latest_month:02d}")
        
        # Process each year
        for year in available_years:
            logger.info(f"\n{'='*80}")
            logger.info(f"Processing forecasts for year {year}")
            logger.info(f"{'='*80}")
            
            # Get available months for this year
            available_months = self.get_available_months(year)
            if not available_months:
                logger.warning(f"No forecast months available for {year}")
                continue
            
            # Download forecasts for each month (NO DELAYS for speed!)
            for month in available_months:
                is_latest = (year == latest_year and month == latest_month)
                results = self.download_forecast_for_month(year, month, is_latest)
                
                # Count successes
                for success in results.values():
                    total_count += 1
                    if success:
                        success_count += 1
        
        logger.info(f"\n{'='*80}")
        logger.info(f"Extraction complete!")
        logger.info(f"Successfully downloaded {success_count}/{total_count} forecast maps")
        logger.info(f"Historical folder: {self.historical_dir}")
        logger.info(f"Latest folder: {self.latest_dir} (issue {latest_year}/{latest_month:02d})")
        logger.info(f"{'='*80}")
        
        # Return success if we got at least some maps
        return success_count > 0

if __name__ == "__main__":
    extractor = INMETMonthlyPrecipitationForecastExtractor()
    extractor.run()


























