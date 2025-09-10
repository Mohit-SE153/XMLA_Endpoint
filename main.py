from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from semantic_matcher import get_matching_file
from utils.date_parser import parse_date_filter
import importlib

app = FastAPI(title="Conversational Analytics API")

# Request schema
class QuestionRequest(BaseModel):
    query: str

@app.post("/handle_question")
def handle_question(request: QuestionRequest):
    try:
        query = request.query

        # Step 1: Use semantic matcher to identify question type
        matched_question = get_matching_file(query)  # e.g. "question_1"

        if not matched_question:
            raise HTTPException(status_code=400, detail="Could not identify the question")

        # Step 2: Parse dates if present
        parsed_date = parse_date_filter(query)

        if parsed_date and isinstance(parsed_date, tuple):
            parsed_date = {
                "start_date": parsed_date[0],
                "end_date": parsed_date[1]
            }

        # Step 3: Dynamically load the corresponding question module
        try:
            question_module = importlib.import_module(matched_question)
        except ModuleNotFoundError:
            raise HTTPException(status_code=500, detail=f"No handler found for {matched_question}")

        # Step 4: Call the processing function from that module
        if hasattr(question_module, "process_question"):
            result = question_module.process_question(query, parsed_date)
        else:
            raise HTTPException(status_code=500, detail=f"{matched_question} missing process_question function")

        # Step 5: Return response
        return {
            "query": query,
            "matched_question": matched_question,
            "parsed_date": parsed_date,
            "result": result
        }

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
