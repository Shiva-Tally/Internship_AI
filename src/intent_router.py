import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
import logging
import os

logger = logging.getLogger(__name__)

class IntentRouter:
    def __init__(self, csv_path: str = "combined_accounting_queries.csv"):
        self.csv_path = csv_path
        self.df = None
        self.vectorizer = None
        self.tfidf_matrix = None
        self._load_data()
        
    def _load_data(self):
        if not os.path.exists(self.csv_path):
            logger.warning(f"Intent routing CSV not found at {self.csv_path}")
            return
            
        try:
            # Load the CSV, dropping rows where 'Query' or 'Category' is missing
            self.df = pd.read_csv(self.csv_path, encoding='utf-8', on_bad_lines='skip')
            self.df = self.df.dropna(subset=['Query', 'Category'])
            
            # Initialize TF-IDF Vectorizer
            self.vectorizer = TfidfVectorizer(stop_words='english', lowercase=True)
            self.tfidf_matrix = self.vectorizer.fit_transform(self.df['Query'])
            
            logger.info(f"Initialized IntentRouter with {len(self.df)} mapped queries.")
        except Exception as e:
            logger.error(f"Failed to load intent routing data: {e}")
            self.df = None
            
    def get_closest_category(self, user_query: str, threshold: float = 0.2):
        """
        Returns a dictionary containing the matched 'Category', 'Report/Source', 
        and 'Remarks' if the similarity score is above the threshold.
        Otherwise, returns None.
        """
        if self.df is None or self.vectorizer is None:
            return None
            
        # Vectorize user query
        query_vec = self.vectorizer.transform([user_query])
        
        # Calculate cosine similarity against all queries
        similarities = cosine_similarity(query_vec, self.tfidf_matrix).flatten()
        
        # Find the index of the highest similarity
        best_idx = similarities.argmax()
        best_score = similarities[best_idx]
        
        if best_score >= threshold:
            row = self.df.iloc[best_idx]
            return {
                "matched_query": row['Query'],
                "category": row['Category'],
                "report_source": row.get('Report/Source', ''),
                "score": best_score
            }
            
        return None

if __name__ == "__main__":
    # Simple standalone test
    router = IntentRouter()
    
    test_queries = [
        "How much quantity of Hard Disk is left?",
        "Show me all my pending bills payable",
        "What is the closing balance of John Doe?",
        "Show me the day book for today"
    ]
    
    for q in test_queries:
        res = router.get_closest_category(q)
        print(f"\nQuery: {q}")
        if res:
            print(f"Matched: '{res['matched_query']}' (Score: {res['score']:.2f})")
            print(f"Category: {res['category']}")
            print(f"Report: {res['report_source']}")
        else:
            print("No good match found.")
