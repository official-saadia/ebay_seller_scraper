import os
from PIL import Image
import imagehash
import csv
import hashlib
from pathlib import Path
import shutil

def compute_hashes_to_csv(input_dir, output_csv="image_hashes.csv", dir=None):
    # Supported image formats
    image_extensions = {'.jpg', '.jpeg', '.png', '.webp', '.bmp', '.gif'}
    
    # Find all image files
    image_files = []
    for root, _, files in os.walk(input_dir):
        for file in files:
            if any(file.lower().endswith(ext) for ext in image_extensions):
                image_files.append(os.path.join(root, file))
    
    print(f"Found {len(image_files)} images in {input_dir}")
    
    # Open CSV file for writing
    with open(output_csv, 'w', newline='', encoding='utf-8') as csvfile:
        writer = csv.writer(csvfile)
        
        # Write header with all useful comparison columns including MD5
        writer.writerow([
            'file_name',           # Filename for quick identification
            'phash',               # Perceptual hash (good for similar images)
            
        ])
        
        # Process each image
        processed_count = 0
        for image_path in image_files:
            try:
                with Image.open(image_path) as img:
                    # Convert to RGB for consistent hashing
                    if img.mode != 'RGB':
                        img = img.convert('RGB')
                   
                    # Compute perceptual hashes
                    phash = str(imagehash.phash(img))

                    # Write to CSV
                    writer.writerow([
                        os.path.basename(image_path),                # file_name
                        phash                                       # phash
                        
                    ])
                    processed_count += 1
                    
                    # Show progress every 100 images
                    if processed_count % 100 == 0:
                        print(f"Processed {processed_count} images...")
                        
            except Exception as e:
                print(f"Error processing {image_path}: {e}")
                continue
    
    print(f"Done! Saved hashes for {processed_count} images to {output_csv}")
    return processed_count

# Usage example
if __name__ == "__main__":
    compute_hashes_to_csv("ebay_scraper/hcaptcha/images/sparrow", "ebay_scraper/hcaptcha/image_hashes_sparrow.csv", "sparrow")
    compute_hashes_to_csv("ebay_scraper/hcaptcha/images/fish_n_birds", "ebay_scraper/hcaptcha/image_hashes_fish_n_birds.csv", "fish_n_birds")