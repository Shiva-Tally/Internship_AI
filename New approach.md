New approach to be considered for LLM Approach requested by our mentors





User gives the query, it goes to a simple agent (it acts as the brain) which gets the understanding of the query so a request is sent to the MCP server and MCP server responds back to the agent with the tools required for the query so tools could be payable, receivable Stock etc. whatever is in tally , Agent gives these to the LLM



Cache db shouldn't be made or sync in MCP as there are tools for that currently in our mcpserver.py

It should be made outside the main pipeline architecture and whatever required is fetched from there

And LLM shouldn't also be there in MCP, it is a bad take

So there are a lot of changes to be made in our pipeline for this





# Batch Processing using DuckDB

To understand why DuckDB is the absolute perfect solution for your batch processing idea, we have to look under the hood at how DuckDB's engine is built.



DuckDB was specifically designed to run on laptops without crashing them. It achieves this using a technique called \*\*Vectorized Out-of-Core Processing\*\*.



Here is a detailed breakdown of exactly how DuckDB automatically handles batch processing for us:



\### 1. The Vectorized Chunks (The Automatic Batches)

When the MCP Server hands DuckDB a massive JSON file of 1 Lakh (100,000) invoices, DuckDB flat-out refuses to load the whole file into RAM.



Instead, DuckDB instantly chunks the data into specific, microscopic batches called "Vectors". By default, DuckDB reads exactly \*\*2,048 rows at a time\*\*.



\### 2. Streaming Aggregations (Math without Memory)

Let's say the Agent wants to find the total outstanding amount for Abhay Limited:

`SELECT SUM(BILLOVERDUE) FROM invoices;`



Here is how DuckDB processes this using its 2,048-row batches:

1\. It loads Batch 1 (Rows 1 to 2048) into RAM. (This takes almost zero memory).

2\. It calculates the SUM for Batch 1 and saves the running total.

3\. \*\*It completely deletes Batch 1 from RAM.\*\*

4\. It loads Batch 2 (Rows 2049 to 4096) into RAM.

5\. It adds the SUM to the running total.



Because it streams the data in chunks and instantly deletes the old batches, \*\*the RAM footprint is completely flat\*\*. It does not matter if Tally returns 10,000 invoices or 10 Million invoices—DuckDB uses the exact same tiny amount of RAM to do the math!



\### 3. Out-of-Core Processing (The Sorting Solution)

You rightly pointed out earlier that sorting data across batches is very difficult. If the Agent wants the Top 10 Overdue Invoices:

`SELECT \\\* FROM invoices ORDER BY BILLOVERDUE DESC LIMIT 10;`



To sort data, the computer \*has\* to compare all the rows against each other. If the data is too big for RAM, Pandas will crash.



DuckDB handles this using \*\*Out-of-Core (Disk Spilling)\*\*.

If DuckDB realizes the batches are getting too big for the laptop's RAM limit, it temporarily writes the batches to your Hard Drive (SSD). It performs the complex sorting math on the physical hard drive rather than the RAM.



This is exactly what you proposed! DuckDB breaks the data down into batches, uses the SSD as a temporary staging ground to process the batches safely, and delivers the exact, flawless result back to the Agent.



\*\*\*

By using DuckDB, we get all the absolute safety benefits of your Batch Processing idea, but we don't have to write a single line of complex chunking logic in Python. We just write standard SQL, and DuckDB handles the batching invisibly in the background.

&#x20;

