KPRS Pumps - Desktop Billing Application
A standalone desktop billing application built with Python and Tkinter for KPRS Pumps. This tool allows for the creation and management of professional, branded invoices and quotations, customer data storage, and financial tracking.



Features
Professional PDF Generation: Create branded invoices and quotations with the company logo and details.

Customer Management: Store and retrieve customer information to speed up document creation.

Invoice & Quotation Modules: Separate workflows for creating quotations and converting them into final invoices.

Status Tracking: Manage the financial status of invoices (Paid, Unpaid, Overdue) for easy accounts receivable tracking.

Dynamic Configuration: A dedicated settings page to update company information (GSTIN, address, bank details) without changing the code.

Data Safety: Built-in database backup and restore functionality to protect valuable business data.

Setup & Installation
This application is designed to be run as a standalone executable after being packaged with PyInstaller.

Prerequisites
Python 3.8+

Running from Source
Clone the repository:

git clone [https://github.com/your-username/your-repository-name.git](https://github.com/your-username/your-repository-name.git)
cd your-repository-name

Create a virtual environment (recommended):

python -m venv venv
# On Windows
venv\Scripts\activate
# On macOS/Linux
source venv/bin/activate

Install dependencies:

pip install -r requirements.txt

Run the application:

python main.py

Creating the Executable
To create a single main.exe file for distribution, run the following command from the project root:

pyinstaller --onefile --windowed --add-data "logo.png;." main.py

The final executable will be located in the dist/ folder.