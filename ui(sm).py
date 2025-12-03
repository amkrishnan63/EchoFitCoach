from os import F_LOCK
import webbrowser

reps_correct = 0 #number of reps correct
total = 0 #total number of reps

depthTOF = False #to mentioned whether it went deep enough or not for squat and deadlift



workout = input("Enter a workout: ")

# Loop until a valid workout is entered
while workout != "deadlift" and workout != "squat":
  print("Try again. ")
  workout = input("Enter a workout: ")

# Once the loop exits, a valid workout has been entered
if workout == "deadlift":
  print("You entered for workout:", workout)
  print("Here is your deadlift link: https://repfitness.com/blogs/training/how-to-deadlift?gad_source=1&gad_campaignid=17245875046&gbraid=0AAAAADGahfSl0eJ2pr4uuQOEbvGF9h144&gclid=CjwKCAiA86_JBhAIEiwA4i9Ju5OZDixMq3uJLQ9k8d96FgmdCBDrSBORifZ720PW2Ge_rleX00Hu7BoC2a4QAvD_BwE")

# Print the link if the workout is 'squat'
if workout == "squat":
  print("You entered for workout:", workout)
  print("Here is your squat link: https://spotebi.com/exercise-guide/squat/")



'''This is just psudeocode for each rep.

for i in range(3):
total++

  if depthTOF == True:
  reps_correct++
  print("Rep: ", i+1 "That is correct. ")


  if depthTOF == False:

    print("Rep: ", i+1 "That is incorrect. ")
    print("That wasn't deep enough. That's ok you will do better next time. ")



m'''




print("You have done ", reps_correct, " correctly. \n")
#print("That is ", (reps_correct/total), "%. ")










