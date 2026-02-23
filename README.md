\# Guest Data Pipeline



\## Overview



This project automates ingestion and reconciliation of property management system (PMS) reports and guest survey data into a structured database for operational reporting.



The goal is to reduce manual data handling and provide consistent, queryable data for internal analysis.



\## Components



\- `import\_pms\_report.py`  

&nbsp; Parses PMS arrival/departure reports and loads structured data into the database.



\- `import\_surveys\_report.py`  

&nbsp; Processes guest survey exports and inserts normalized survey results.



\- `reconcile\_surveys.py`  

&nbsp; Matches survey responses to guest records and resolves discrepancies.



\## Technologies Used



\- Python

\- SQL

\- Relational database schema design

\- CSV parsing and transformation

\- Basic ETL workflow design



\## Data Flow



1\. CSV reports are exported from PMS and survey systems.

2\. Python scripts validate and transform raw data.

3\. Cleaned data is inserted into structured relational tables.

4\. Reconciliation logic ensures survey responses align with guest records.



\## Design Considerations



\- Data validation and transformation occur before database insertion.

\- The system is designed for repeatable execution as new reports arrive.



\## Future Improvements



\- Convert scripts into a scheduled job (cron or task scheduler)

\- Add logging and error handling framework

\- Containerize the pipeline

\- Add automated testing

