import os
import shutil
import sys

def restructure_directories(root_dir):
    """
    Splits folder names by underscore, creates the resulting nested path, 
    and moves the contents of the original folder into the new nested structure.

    Args:
        root_dir (str): The path to the root directory containing the folders 
                        to be restructured.
    """
    
    # 1. Check if the root directory exists
    if not os.path.isdir(root_dir):
        print(f"Error: Root directory not found at '{root_dir}'")
        return

    print(f"--- Starting Folder Restructuring in: {root_dir} ---")
    
    # Get all entries in the root directory
    entries = os.listdir(root_dir)
    
    # Filter for directories that contain an underscore, as per your request
    folders_to_process = [
        entry for entry in entries
        if os.path.isdir(os.path.join(root_dir, entry)) and '_' in entry
    ]

    if not folders_to_process:
        print("No folders found matching the pattern (containing '_') to restructure.")
        return

    # Process each folder
    for old_folder_name in folders_to_process:
        old_folder_path = os.path.join(root_dir, old_folder_name)
        
        # 2. Split the folder name by underscore
        parts = old_folder_name.split('_')
        
        # 3. Create the new relative path: part1/part2/part3/...
        # The content of the original folder moves into the last part.
        new_relative_path = os.path.join(*parts)
        
        # 4. Construct the full new path
        new_folder_path = os.path.join(root_dir, new_relative_path)

        print(f"\nProcessing: '{old_folder_name}'")
        print(f"    New structure: '{new_relative_path}'")
        
        try:
            # 5. Create the new nested directory structure (handles merging automatically)
            # os.makedirs creates all necessary intermediate directories (p1, p1/p2, etc.)
            os.makedirs(new_folder_path, exist_ok=True)
            print(f"    Created/ensured path: '{new_folder_path}'")
            
            # 6. Move the *contents* of the old folder into the new, deep folder
            # This is the core operation. We iterate through everything in the old folder
            for item in os.listdir(old_folder_path):
                source_path = os.path.join(old_folder_path, item)
                destination_path = os.path.join(new_folder_path, item)
                
                # Use shutil.move to move files and directories
                shutil.move(source_path, destination_path)
                # print(f"        Moved: {item}")

            # 7. Remove the now-empty original folder
            # Note: The `os.rmdir` command will fail if the folder is not empty.
            os.rmdir(old_folder_path)
            print(f"    Successfully moved contents and deleted original folder: '{old_folder_name}'")

        except Exception as e:
            print(f"    An error occurred while processing '{old_folder_name}': {e}")
            # If an error occurs (e.g., file permission), we move to the next folder

    print("\n--- Restructuring Complete ---")
    print(f"Check your root directory: '{root_dir}' for the new structure.")


if __name__ == "__main__":
    # Check if a directory path was provided as a command-line argument
    if len(sys.argv) < 2:
        print("Usage: python restructure_folders.py <path_to_root_directory>")
        print("\nExample: python restructure_folders.py /Users/user/Desktop/k5learning")
        sys.exit(1)

    # The first argument (index 1) after the script name (index 0) is the path
    root_directory_path = sys.argv[1]
    restructure_directories(root_directory_path)