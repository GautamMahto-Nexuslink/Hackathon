"""Curated, region-aware Indian name pools (synthetic combinations only)."""
from __future__ import annotations

COMMUNITIES = {
    "marathi": dict(
        m="Aarav Omkar Siddharth Pranav Aditya Rohan Sachin Mahesh Ganesh Sanjay Vinayak Prakash Suresh Nitin Amol Sagar Tushar Yash Shubham Vikas Dattatray Shrikant Mangesh Rahul Abhijit Atharva Vedant Swapnil Ajinkya Nikhil".split(),
        f="Ananya Sneha Pooja Priyanka Snehal Ashwini Madhuri Sunita Shubhangi Vaishali Rutuja Sayali Gauri Mrunal Aarya Swati Manisha Kavita Anjali Neha Shraddha Pallavi Smita Radhika Ira Prajakta Ketaki Aditi Minal Varsha".split(),
        last="Patil Deshmukh Kulkarni Joshi Pawar Jadhav Shinde More Gaikwad Chavan Deshpande Bhosale Kale Salunkhe Kadam Mane Phadke Gokhale Apte Sawant Thorat Wagh Naik Shirke Kamble Jagtap Karande Dhole Ghorpade Lokhande".split(),
        language={"Marathi": 0.8, "English": 0.2}),
    "hindi": dict(
        m="Amit Rajesh Sunil Vikram Rakesh Manoj Anil Deepak Arjun Kunal Vivek Ravi Ashok Ramesh Harish Mohit Rohit Ankit Saurabh Gaurav Pankaj Alok Dinesh Naveen Ishaan Kabir Vihaan Aryan Shivam Abhishek".split(),
        f="Priya Neha Kavita Sunita Anita Rekha Pooja Shalini Nisha Ritu Meena Seema Geeta Asha Divya Shweta Aditi Kriti Ananya Saanvi Diya Pari Sakshi Komal Rashmi Preeti Sonam Jyoti Kiran Swati".split(),
        last="Sharma Verma Gupta Singh Yadav Mishra Pandey Tiwari Srivastava Chauhan Agarwal Saxena Dubey Tripathi Kumar Rathore Thakur Jain Bansal Shukla Pathak Rawat Bisht Chaudhary Dwivedi".split(),
        language={"Hindi": 0.85, "English": 0.15}),
    "urdu": dict(
        m="Imran Faizan Salman Arif Zubair Irfan Aamir Sameer Shahid Javed Rehan Adil Danish Farhan Asif".split(),
        f="Ayesha Fatima Sana Zoya Nazia Rukhsar Farhana Shabana Heena Alina Mehnaz Rubina Tabassum Saba Nargis".split(),
        last="Khan Shaikh Ansari Qureshi Siddiqui Syed Pathan Mirza Momin Sayyed Inamdar Tamboli".split(),
        language={"Hindi": 0.6, "Urdu": 0.3, "English": 0.1}),
    "tamil": dict(
        m="Karthik Arun Senthil Murugan Ramesh Suresh Balaji Prakash Vignesh Saravanan Dinesh Ganesh Raja Selvam Manikandan Kumaran Aravind Harish Gokul Siddharth".split(),
        f="Priya Lakshmi Kavitha Meena Divya Revathi Anitha Deepa Saranya Gayathri Malathi Nandhini Janani Keerthana Sangeetha Vidhya Uma Shanthi Pavithra Abinaya".split(),
        last="Subramanian Krishnan Rajendran Natarajan Venkatesan Raman Pillai Iyer Murugesan Ramasamy Sundaram Chandrasekaran Annamalai Balasubramanian Gopalan Selvaraj Arumugam Kannan Palanisamy Shanmugam".split(),
        language={"Tamil": 0.75, "English": 0.25}),
    "bengali": dict(
        m="Arindam Souvik Sourav Debashis Partha Abhijit Subhajit Arnab Indranil Sayan Tanmoy Rana Anirban Biswajit Supriyo".split(),
        f="Rupa Moumita Sreya Payel Tanushree Ananya Riya Sudeshna Mitali Debjani Sanchita Ishita Poulami Rima Swati".split(),
        last="Banerjee Chatterjee Mukherjee Das Ghosh Bose Sen Roy Dutta Chakraborty Bhattacharya Saha Mondal Sarkar Paul".split(),
        language={"Bengali": 0.8, "English": 0.2}),
    "telugu": dict(
        m="Srinivas Venkatesh Suresh Naresh Krishna Mahesh Ramakrishna Anil Chaitanya Praveen Vamsi Harsha Kiran Sai Ravi".split(),
        f="Lakshmi Sravani Swathi Padma Anusha Bhavani Sirisha Divya Keerthi Madhavi Haritha Sindhu Lavanya Pavani Sailaja".split(),
        last="Reddy Rao Naidu Chowdary Varma Raju Goud Sastry Murthy Prasad Kondapalli Vemula".split(),
        language={"Telugu": 0.8, "English": 0.2}),
    "kannada": dict(
        m="Manjunath Raghavendra Shivakumar Prashanth Kiran Santosh Girish Nagaraj Puneeth Darshan".split(),
        f="Shilpa Kavya Pooja Rashmi Deepa Sowmya Bhavya Shruthi Ramya Nandini".split(),
        last="Gowda Shetty Hegde Rao Kamath Bhat Nayak Shenoy Kulkarni Patil".split(),
        language={"Kannada": 0.7, "English": 0.3}),
    "gujarati": dict(
        m="Hardik Jignesh Bhavesh Ketan Nirav Parth Dhruv Chirag Mehul Harsh".split(),
        f="Hetal Krupa Dhara Nidhi Pooja Riddhi Komal Jinal Foram Khushi".split(),
        last="Patel Shah Desai Mehta Trivedi Parikh Joshi Modi Bhatt Panchal".split(),
        language={"Gujarati": 0.7, "English": 0.3}),
    "malayali": dict(
        m="Arjun Anoop Rahul Vishnu Sreejith Jithin Akhil Sandeep Midhun Abhilash".split(),
        f="Anjali Aswathy Lakshmi Divya Reshma Athira Neethu Sreelakshmi Gopika Anju".split(),
        last="Nair Menon Pillai Kurup Varghese Thomas Joseph Kurian Nambiar Panicker".split(),
        language={"Malayalam": 0.6, "English": 0.4}),
    "punjabi": dict(
        m="Gurpreet Harpreet Manpreet Jaspreet Amandeep Navdeep Rajinder Sukhwinder Karan Jasmeet".split(),
        f="Simran Harleen Navneet Jasleen Gurleen Manjeet Kirandeep Amrit Rupinder Parminder".split(),
        last="Singh Gill Sandhu Dhillon Grewal Sidhu Bajwa Randhawa Brar Ahluwalia".split(),
        language={"Punjabi": 0.7, "Hindi": 0.2, "English": 0.1}),
    "christian": dict(
        m="John Joseph Thomas Francis Anthony Melvin Royston Clinton Wilson Neil".split(),
        f="Mary Teresa Grace Sharon Jennifer Melissa Reema Sheryl Lavina Joyce".split(),
        last="D'Souza Fernandes Pereira Rodrigues D'Silva Lobo Gomes Pinto Coutinho Mascarenhas".split(),
        language={"English": 0.8, "Marathi": 0.2}),
}

# Community mix of Pune-area residents (the hospital's catchment) and of out-of-state referrals
MAHARASHTRA_COMMUNITY = {"marathi": 0.55, "hindi": 0.17, "urdu": 0.07, "tamil": 0.04, "telugu": 0.03, "bengali": 0.03,
                         "kannada": 0.03, "gujarati": 0.03, "malayali": 0.02, "punjabi": 0.015, "christian": 0.015}

# (city, state, pin prefix, community for out-of-state, weight)
RESIDENCES = [
    ("Pune", "Maharashtra", "411", None, 0.56), ("Pimpri-Chinchwad", "Maharashtra", "411", None, 0.14),
    ("Mumbai", "Maharashtra", "400", None, 0.03), ("Satara", "Maharashtra", "415", None, 0.025), ("Ahmednagar", "Maharashtra", "414", None, 0.02),
    ("Solapur", "Maharashtra", "413", None, 0.015), ("Nashik", "Maharashtra", "422", None, 0.015), ("Kolhapur", "Maharashtra", "416", None, 0.01),
    ("Lucknow", "Uttar Pradesh", "226", "hindi", 0.02), ("Patna", "Bihar", "800", "hindi", 0.015), ("Bhopal", "Madhya Pradesh", "462", "hindi", 0.01),
    ("Jaipur", "Rajasthan", "302", "hindi", 0.01), ("New Delhi", "Delhi", "110", "hindi", 0.01), ("Chennai", "Tamil Nadu", "600", "tamil", 0.015),
    ("Coimbatore", "Tamil Nadu", "641", "tamil", 0.008), ("Kolkata", "West Bengal", "700", "bengali", 0.012), ("Hyderabad", "Telangana", "500", "telugu", 0.015),
    ("Visakhapatnam", "Andhra Pradesh", "530", "telugu", 0.007), ("Bengaluru", "Karnataka", "560", "kannada", 0.015), ("Belagavi", "Karnataka", "590", "kannada", 0.008),
    ("Ahmedabad", "Gujarat", "380", "gujarati", 0.01), ("Kochi", "Kerala", "682", "malayali", 0.007), ("Ludhiana", "Punjab", "141", "punjabi", 0.005),
    ("Panaji", "Goa", "403", "christian", 0.005),
]

DOCTOR_FIRST_M = "Anand Rajiv Sanjay Mihir Nikhil Vivek Sameer Ashutosh Pradeep Harshad Kedar Raghav Sudhir Manish Arvind Girish Tejas Ajay Kiran Mandar Rohit Sunil Abhay Parag Yogesh Shreyas Venkat Imtiaz Farhan Joel".split()
DOCTOR_FIRST_F = "Meera Shalaka Anjali Revati Nandini Smita Rupali Asmita Vandana Kalpana Sujata Archana Supriya Madhavi Gayatri Leena Aparna Rohini Sheetal Pallavi Nazneen Shirin Lakshmi Sowmya".split()
DOCTOR_LAST = "Kulkarni Deshpande Joshi Apte Gokhale Ranade Bapat Sathe Karmarkar Phadnis Sharma Mehta Iyer Menon Rao Reddy Banerjee Sen Kapoor Malhotra Shah Desai Nair Pillai Khan Siddiqui Fernandes Bhide Paranjape Natu Agashe Limaye Oak Mhatre Chitale Vaidya Godbole Dixit".split()
