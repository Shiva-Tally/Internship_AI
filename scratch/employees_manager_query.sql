SELECT
    e.EmployeeName AS EmployeeName,
    m.EmployeeName AS ManagerName,
    e.Department   AS Department
FROM Employees e
LEFT JOIN Employees m
       ON e.ManagerID = m.EmployeeID
WHERE e.Department = 'Electronics'
ORDER BY e.EmployeeID;
