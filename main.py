import os
import requests
from pathlib import Path
from urllib.parse import urlparse, unquote, urljoin
from bs4 import BeautifulSoup
import time
import re
import asyncio
import aiohttp
from concurrent.futures import ThreadPoolExecutor
import threading

# Configuration
MAX_CONCURRENT_DOWNLOADS = 20

def sanitize_filename(name):
    """Remove or replace characters that are invalid in filenames."""
    name = re.sub(r'[<>:"/\\|?*]', '', name)
    name = re.sub(r'\s+', ' ', name)
    name = name.strip('. ')
    if len(name) > 200:
        name = name[:200]
    return name or "unnamed"

def fetch_document(url, max_retries=3):
    """Fetch HTML document with retry logic."""
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
    }
    
    for attempt in range(max_retries):
        try:
            response = requests.get(url, headers=headers, timeout=30)
            response.raise_for_status()
            return BeautifulSoup(response.text, 'html.parser')
        except Exception as e:
            print(f"  Attempt {attempt + 1} failed: {str(e)}")
            if attempt < max_retries - 1:
                time.sleep(2)
    
    return None

def extract_root_level_pages(soup, root_url):
    """Extract all root level page URLs from the menu."""
    pages = []
    menu_items = soup.select('.menu.menu-level-2 .menu-item > a')
    
    for link in menu_items:
        href = link.get('href')
        if href:
            full_url = urljoin(root_url, href)
            pages.append(full_url)
    
    return pages

def is_worksheet_page(soup):
    """Check if page contains direct worksheet links."""
    return soup.select_one(".additional-links-url") is not None

def extract_worksheet_urls(soup, base_url):
    """Extract PDF worksheet URLs from a worksheet page."""
    pdfs = []
    links = soup.select(".additional-links-url a")
    
    for link in links:
        href = link.get('href')
        if href and href.lower().endswith('.pdf'):
            full_url = urljoin(base_url, href)
            pdfs.append(full_url)
    
    return pdfs

def extract_topic_structure(soup, page_url):
    """Extract topics and their subtopic links from a page."""
    # Try table-based structure first
    table = soup.select_one(".worksheet-table")
    if table:
        print("Extracting topics from table-based structure...")
        topics = extract_table_based_topics(table, page_url)
        if topics:
            return topics
    
    # Try flat structure (h2 + p siblings)
    print("Extracting topics from flat structure...")
    topics = extract_flat_based_topics(soup, page_url)
    if topics:
        return topics
    
    # Try alternative flat structure (look in divs with class content)
    print("Trying alternative flat structure...")
    content_div = soup.select_one("div.content")
    if content_div:
        topics = extract_flat_based_topics(content_div, page_url)
        if topics:
            return topics
    
    # Last resort: look for any h2.blue-subtitle anywhere in the document
    print("Searching entire document for topics...")
    h2_elements = soup.select("h2.blue-subtitle")
    if h2_elements:
        print(f"Found {len(h2_elements)} h2.blue-subtitle elements")
        topics = []
        
        for h2 in h2_elements:
            topic_title = h2.get_text(strip=True)
            print(f"  Processing topic: {topic_title}")
            topic_links = []
            
            # Try to find the parent container
            parent = h2.find_parent()
            
            # Look for links after this h2 within reasonable scope
            # Method 1: Check next siblings
            current = h2.find_next_sibling()
            checked_elements = 0
            
            while current and checked_elements < 20:  # Check up to 20 siblings
                checked_elements += 1
                
                # Stop if we hit another h2.blue-subtitle
                if current.name == 'h2' and 'blue-subtitle' in current.get('class', []):
                    break
                
                # Look for links in various containers
                if current.name in ['p', 'div', 'ul', 'li']:
                    links = current.select("a")
                    for link in links:
                        href = link.get('href')
                        if href and '#' not in href and not href.startswith('javascript'):
                            full_url = urljoin(page_url, href)
                            link_text = link.get_text(strip=True)
                            if link_text:  # Only add non-empty links
                                topic_links.append({
                                    'title': link_text,
                                    'url': full_url
                                })
                
                current = current.find_next_sibling()
            
            # Method 2: If no links found, look in the parent's next siblings
            if not topic_links and parent:
                current = parent.find_next_sibling()
                checked_elements = 0
                
                while current and checked_elements < 10:
                    checked_elements += 1
                    
                    # Check if this sibling contains h2.blue-subtitle (next topic)
                    if current.select_one("h2.blue-subtitle"):
                        break
                    
                    links = current.select("a")
                    for link in links:
                        href = link.get('href')
                        if href and '#' not in href and not href.startswith('javascript'):
                            full_url = urljoin(page_url, href)
                            link_text = link.get_text(strip=True)
                            if link_text:
                                topic_links.append({
                                    'title': link_text,
                                    'url': full_url
                                })
                    
                    current = current.find_next_sibling()
            
            print(f"    Found {len(topic_links)} links")
            
            if topic_links:
                topics.append({
                    'title': topic_title,
                    'subtopics': [{'links': topic_links}]
                })
        
        return topics
    
    print("No topics found with any method")
    return []

def extract_table_based_topics(table, page_url):
    """Extract topics from table-based structure."""
    rows = table.select("tr")
    topics = []
    current_topic = None
    
    for tr in rows:
        h2 = tr.select_one("h2.blue-subtitle")
        if h2:
            if current_topic:
                topics.append(current_topic)
            current_topic = {
                'title': h2.get_text(strip=True),
                'subtopics': []
            }
            continue
        
        if current_topic:
            links = tr.select("td a")
            topic_links = []
            for link in links:
                href = link.get('href')
                if href and '#' not in href:
                    full_url = urljoin(page_url, href)
                    topic_links.append({
                        'title': link.get_text(strip=True),
                        'url': full_url
                    })
            
            if topic_links:
                current_topic['subtopics'].append({'links': topic_links})
    
    if current_topic:
        topics.append(current_topic)
    
    return topics

def extract_flat_based_topics(soup, page_url):
    """Extract topics from flat structure (h2 siblings with p tags)."""
    # Find all h2.blue-subtitle elements
    h2_elements = soup.select("h2.blue-subtitle")
    topics = []
    
    for h2 in h2_elements:
        topic_title = h2.get_text(strip=True)
        topic_links = []
        
        # Get all following siblings until the next h2
        current = h2.find_next_sibling()
        
        while current:
            # Stop if we hit another h2.blue-subtitle
            if current.name == 'h2' and 'blue-subtitle' in current.get('class', []):
                break
            
            # Look for links in p tags
            if current.name == 'p':
                links = current.select("a")
                for link in links:
                    href = link.get('href')
                    if href and '#' not in href:
                        full_url = urljoin(page_url, href)
                        topic_links.append({
                            'title': link.get_text(strip=True),
                            'url': full_url
                        })
            
            current = current.find_next_sibling()
        
        if topic_links:
            topics.append({
                'title': topic_title,
                'subtopics': [{'links': topic_links}]
            })
    
    return topics

def expand_topics_with_worksheets(topics):
    """Expand topics by fetching worksheet URLs from subtopic pages."""
    result = []
    
    for topic in topics:
        expanded = {
            'title': topic['title'],
            'worksheets': []
        }
        
        print(f"\n  Expanding topic: {topic['title']}")
        
        for group in topic.get('subtopics', []):
            for link in group.get('links', []):
                try:
                    print(f"    Fetching: {link['title']}")
                    soup = fetch_document(link['url'])
                    
                    if soup and is_worksheet_page(soup):
                        pdfs = extract_worksheet_urls(soup, link['url'])
                        expanded['worksheets'].extend(pdfs)
                        print(f"      Found {len(pdfs)} PDFs")
                    
                    time.sleep(0.5)  # Be respectful
                    
                except Exception as e:
                    print(f"      ✗ Error: {str(e)}")
        
        # Remove duplicates
        expanded['worksheets'] = list(set(expanded['worksheets']))
        result.append(expanded)
    
    return result

async def download_pdf_async(session, url, filepath, semaphore, stats_lock, stats):
    """Download a PDF file asynchronously with semaphore control."""
    filename = os.path.basename(filepath)
    
    # Check if file already exists
    if os.path.exists(filepath):
        print(f"    ⊙ Already exists: {filename}")
        async with stats_lock:
            stats['downloaded'] += 1
        return True
    
    async with semaphore:
        for attempt in range(3):
            try:
                print(f"    Downloading: {filename}")
                
                headers = {
                    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
                }
                
                async with session.get(url, headers=headers, timeout=30) as response:
                    response.raise_for_status()
                    
                    # Ensure directory exists
                    os.makedirs(os.path.dirname(filepath), exist_ok=True)
                    
                    # Write file
                    with open(filepath, 'wb') as f:
                        async for chunk in response.content.iter_chunked(8192):
                            f.write(chunk)
                
                print(f"    ✓ Success: {filename}")
                async with stats_lock:
                    stats['downloaded'] += 1
                return True
                
            except Exception as e:
                print(f"    ✗ Attempt {attempt + 1} failed for {filename}: {str(e)}")
                if attempt < 2:
                    await asyncio.sleep(2)
        
        async with stats_lock:
            stats['failed'] += 1
        return False

async def download_all_pdfs_parallel(pdf_list, max_concurrent=MAX_CONCURRENT_DOWNLOADS):
    """Download multiple PDFs in parallel using asyncio and semaphore."""
    semaphore = asyncio.Semaphore(max_concurrent)
    stats_lock = asyncio.Lock()
    stats = {'downloaded': 0, 'failed': 0}
    
    connector = aiohttp.TCPConnector(limit=max_concurrent, limit_per_host=10)
    timeout = aiohttp.ClientTimeout(total=60, connect=30)
    
    async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
        tasks = [
            download_pdf_async(session, url, filepath, semaphore, stats_lock, stats)
            for url, filepath in pdf_list
        ]
        
        await asyncio.gather(*tasks, return_exceptions=True)
    
    return stats['downloaded'], stats['failed']

def get_filename_from_url(url):
    """Extract filename from URL."""
    parsed = urlparse(url)
    filename = unquote(os.path.basename(parsed.path))
    return filename if filename else "worksheet.pdf"

def process_page(page_url, page_folder, page_idx=0):
    """Process a single page and return list of PDFs to download."""
    all_pdfs_to_download = []
    
    try:
        soup = fetch_document(page_url)
        if not soup:
            print("✗ Failed to fetch page")
            return all_pdfs_to_download
        
        # Check if it's a direct worksheet page
        if is_worksheet_page(soup):
            print("Direct worksheet page detected")
            pdfs = extract_worksheet_urls(soup, page_url)
            
            topic_folder = os.path.join(page_folder, "Worksheets")
            os.makedirs(topic_folder, exist_ok=True)
            
            print(f"  Found {len(pdfs)} PDFs")
            
            for pdf_url in pdfs:
                filename = get_filename_from_url(pdf_url)
                filepath = os.path.join(topic_folder, sanitize_filename(filename))
                all_pdfs_to_download.append((pdf_url, filepath))
        
        else:
            # Extract topic structure
            print("Topic-based page detected")
            topics = extract_topic_structure(soup, page_url)
            print(f"  Found {len(topics)} topics")
            
            # Expand topics with worksheets
            expanded_topics = expand_topics_with_worksheets(topics)
            
            # Collect worksheets for each topic
            for topic in expanded_topics:
                if not topic['worksheets']:
                    continue
                
                print(f"\n  Topic: {topic['title']}")
                topic_folder = os.path.join(page_folder, sanitize_filename(topic['title']))
                os.makedirs(topic_folder, exist_ok=True)
                
                print(f"  Queuing {len(topic['worksheets'])} worksheets for download")
                
                for pdf_url in topic['worksheets']:
                    filename = get_filename_from_url(pdf_url)
                    filepath = os.path.join(topic_folder, sanitize_filename(filename))
                    all_pdfs_to_download.append((pdf_url, filepath))
    
    except Exception as e:
        print(f"✗ Error processing page: {str(e)}")
    
    return all_pdfs_to_download

def scrape_and_download(root_url, output_dir):
    """Scrape website and download all worksheets."""
    
    print(f"\n{'='*70}")
    print(f"SCRAPING: {root_url}")
    print(f"{'='*70}\n")
    
    # Create output directory based on root URL
    parsed = urlparse(root_url)
    site_name = parsed.netloc.replace('www.', '').replace('.', '_')
    site_folder = os.path.join(output_dir, sanitize_filename(site_name))
    os.makedirs(site_folder, exist_ok=True)
    
    # Fetch root page
    print("Fetching root page...")
    root_soup = fetch_document(root_url)
    if not root_soup:
        print("✗ Failed to fetch root page")
        return
    
    # Extract all pages from menu
    pages = extract_root_level_pages(root_soup, root_url)
    
    total_downloaded = 0
    total_failed = 0
    
    # Collect all PDFs to download (with their paths)
    all_pdfs_to_download = []
    
    # If no pages found, treat root URL as a topic page itself
    if not pages:
        print("✓ No menu pages found - treating root URL as topic page\n")
        
        print(f"\n{'-'*70}")
        print(f"Processing root page as topic page: {root_url}")
        print(f"{'-'*70}")
        
        # Create folder for root page
        page_path = parsed.path.strip('/').replace('/', '_')
        page_name = page_path or 'root_page'
        page_folder = os.path.join(site_folder, sanitize_filename(page_name))
        
        # Process the root page as a topic page
        all_pdfs_to_download.extend(process_page(root_url, page_folder))
    
    else:
        # Process multiple pages from menu
        print(f"✓ Found {len(pages)} pages to scrape\n")
        
        for page_idx, page_url in enumerate(pages):
            print(f"\n{'-'*70}")
            print(f"Page {page_idx + 1}/{len(pages)}: {page_url}")
            print(f"{'-'*70}")
            
            # Create page folder
            page_path = urlparse(page_url).path.strip('/').replace('/', '_')
            page_name = page_path or f'page_{page_idx}'
            page_folder = os.path.join(site_folder, sanitize_filename(page_name))
            
            # Process the page
            all_pdfs_to_download.extend(process_page(page_url, page_folder, page_idx))
    
    # Download all PDFs in parallel
    if all_pdfs_to_download:
        print(f"\n{'='*70}")
        print(f"DOWNLOADING {len(all_pdfs_to_download)} PDFs IN PARALLEL")
        print(f"Max concurrent downloads: {MAX_CONCURRENT_DOWNLOADS}")
        print(f"{'='*70}\n")
        
        downloaded, failed = asyncio.run(download_all_pdfs_parallel(all_pdfs_to_download))
        total_downloaded = downloaded
        total_failed = failed
    
    print(f"\n{'='*70}")
    print(f"COMPLETED: {root_url}")
    print(f"✓ Downloaded: {total_downloaded}")
    print(f"✗ Failed: {total_failed}")
    print(f"Output: {site_folder}")
    print(f"{'='*70}\n")

def main():
    """Main function to process multiple root URLs."""
    
   # Configuration
    ROOT_URLS = [
        # "https://www.k5learning.com/free-math-worksheets/first-grade-1",
        # "https://www.k5learning.com/reading-comprehension-worksheets/first-grade-1",
        # "https://www.k5learning.com/vocabulary-worksheets/first-grade-1",
        "https://www.k5learning.com/spelling-worksheets/first-grade-1",
        # "https://www.k5learning.com/free-grammar-worksheets/first-grade-1",
        # "https://www.k5learning.com/science-worksheets/first-grade-1"
    ]
    
    OUTPUT_DIR = "downloaded_worksheets"
    
    # Create base output directory
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    
    print(f"\n{'#'*70}")
    print(f"AUTOMATED WORKSHEET DOWNLOADER (PARALLEL)")
    print(f"{'#'*70}")
    print(f"\nOutput directory: {os.path.abspath(OUTPUT_DIR)}")
    print(f"Root URLs to process: {len(ROOT_URLS)}")
    print(f"Max concurrent downloads: {MAX_CONCURRENT_DOWNLOADS}")
    
    # Process each root URL
    for root_url in ROOT_URLS:
        scrape_and_download(root_url, OUTPUT_DIR)
    
    print(f"\n{'#'*70}")
    print(f"ALL DONE!")
    print(f"Check the '{OUTPUT_DIR}' folder for your downloads")
    print(f"{'#'*70}\n")

if __name__ == "__main__":
    main()